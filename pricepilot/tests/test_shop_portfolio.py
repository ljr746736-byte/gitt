import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import agent_orchestrator as agent, gpt_dialogue, shop_portfolio


def two_products(basis='estimated'):
    return {
        'fixed': 3000, 'basis': basis,
        'rows': [
            {'name':'短袖', 'price':60, 'cost':30, 'fee':0, 'mix':60 if basis=='estimated' else 6000},
            {'name':'长裤', 'price':100, 'cost':60, 'fee':0, 'mix':40 if basis=='estimated' else 4000},
        ]
    }


class ShopPortfolioTests(unittest.TestCase):
    def test_estimated_versus_observed(self):
        for basis, label in [('estimated','估计'),('observed','实际营业额')]:
            with self.subTest(basis=basis):
                answer = shop_portfolio.calculate(two_products(basis))
                self.assertIn('6,521.74', answer)
                self.assertIn('46.00%', answer)
                self.assertIn(label, answer)
                self.assertEqual('3,478.26' in answer, basis=='observed')

    def test_invalid_trial_plan_gives_actionable_error(self):
        with self.assertRaisesRegex(ValueError, '试卖方案格式有误'):
            shop_portfolio.import_product({'Product': {'name':'短袖'}, 'TrialPlan':'坏数据'})

    def test_losses_reduce_whole_store_margin(self):
        data = two_products()
        data['rows'][1]['cost'] = 120
        answer = shop_portfolio.calculate(data)
        self.assertIn('13,636.37', answer)
        self.assertIn('亏 20.00', answer)
        data['rows'][0]['cost'] = 80
        answer = shop_portfolio.calculate(data)
        self.assertIn('无法覆盖', answer)
        self.assertNotIn('13,636.37', answer)

    def test_unconfirmed_is_different_from_zero(self):
        data = two_products()
        for missing in ({}, {'labor':0}, {'depreciation':0}):
            with self.subTest(missing=missing):
                self.assertIn('待补', shop_portfolio.calculate({**data, **missing}))
        self.assertNotIn('待补', shop_portfolio.calculate({**data, 'labor':0, 'depreciation':0}))
        self.assertIn('10,869.57', shop_portfolio.calculate({**data, 'labor':1800, 'depreciation':200}))
        data['rows'][0]['fee'] = ''
        with self.assertRaises(ValueError):
            shop_portfolio.calculate(data)

    def test_no_extra_cent_on_exact_break_even(self):
        data = {'fixed':45, 'basis':'estimated',
                'rows':[{'name':'袜子', 'price':2, 'cost':1, 'fee':5, 'mix':100}]}
        self.assertIn('100.00 元', shop_portfolio.calculate(data))

    def test_bad_mix_is_not_normalized(self):
        data = two_products()
        data['rows'][0]['mix'] = 30
        with self.assertRaises(ValueError):
            shop_portfolio.calculate(data)
        data = two_products('observed')
        for row in data['rows']:
            row['mix'] = 0
        with self.assertRaises(ValueError):
            shop_portfolio.calculate(data)


class PortfolioConversationTests(unittest.TestCase):
    PROMPT = ('算整店保本：每月固定支出3000元，短袖售价60元，成本30元，抽成0%，占比60%；'
              '长裤售价100元，成本60元，抽成0%，占比40%。')

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(agent, 'DB_PATH', Path(tmp) / 'test.db'))
        self.enterContext(patch.object(gpt_dialogue, 'settings', return_value=('', 'unused', '')))
        self.sid = None

    def send(self, text='', action='message', extra=None):
        result = agent.handle_message(self.sid, text, action, extra)
        self.sid = result['session_id']
        return result

    def test_edit_resume_reset(self):
        self.assertIn('6,521.74', self.send(self.PROMPT)['reply'])
        edited = self.send('每月固定支出改成4000元，其他不变，再算一次。')
        self.assertIn('8,695.66', edited['reply'])
        self.assertIn('8,695.66', self.send('整店保本线是多少？')['reply'])
        resumed = self.send(action='resume')['state']
        self.assertIn('8,695.66', resumed['history'][-1]['text'])
        self.assertNotIn('shop_portfolio', self.send(action='reset')['state'])

    def test_incomplete_produces_editable_draft(self):
        result = self.send('我想算整店保本，固定支出3000元，短袖售价60元，成本30元。')
        draft = result['state']['portfolio_draft']
        self.assertEqual(float(draft['fixed']), 3000)
        self.assertEqual(draft['rows'][0]['name'], '短袖')
        self.assertFalse(draft['rows'][0].get('fee'))
        self.assertNotIn('shop_portfolio', result['state'])
        self.assertIn('6,521.74', self.send(action='portfolio', extra=two_products())['reply'])
        self.assertNotIn('portfolio_draft', self.send(action='resume')['state'])

    def test_different_months_cannot_claim_observed_same_month(self):
        result = self.send('整店怎么保本？短袖售价60元，成本30元，抽成0%，11月营业额6000元；'
                           '长裤售价100元，成本60元，抽成0%，12月营业额4000元。固定支出3000元。')
        self.assertNotIn('shop_portfolio', result['state'])
        self.assertNotIn('按同一个月的实际营业额计算', result['reply'])
