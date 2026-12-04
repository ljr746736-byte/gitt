from pathlib import Path
import hashlib,shutil,subprocess,json,re
root=Path.cwd()/'kb-work'
example=root/'delivery'/'T032-知识库'
practice=root/'practice';practice.mkdir()
remote=practice/'team.git'; owner=practice/'maintainer'; peer=practice/'peer'
def git(c,*args,ok=True):
 p=subprocess.run(['git','-C',str(c),*args],text=True,capture_output=True)
 if ok and p.returncode: raise RuntimeError((args,p.stderr))
 return p
def prepare(c,name):
 git(c,'config','user.name',name);git(c,'config','user.email','practice@example.invalid');git(c,'config','commit.gpgsign','false');git(c,'config','core.autocrlf','false')
def sha(c):return git(c,'rev-parse','HEAD').stdout.strip()
def check_links(c):
 for p in c.rglob('*.md'):
  if '.git' in p.parts:continue
  for target in re.findall(r'!?\[[^\]\n]+\]\(([^)\n]+)\)',p.read_text()):
   if target.startswith(('http://','https://','#')):continue
   assert (p.parent/target.split('#')[0]).exists(),(p,target)
def edit(c,pair,extra):
 f=c/'知识'/'19元与29元怎么算.md';t=f.read_text();assert t.count(pair)==1;f.write_text(t.replace(pair,extra))
git(practice,'init','--bare','--initial-branch=main',str(remote))
git(practice,'clone',remote.as_uri(),str(owner));prepare(owner,'知识库演练维护者')
shutil.copytree(example,owner,dirs_exist_ok=True);check_links(owner)
git(owner,'add','--','.');git(owner,'commit','-m','建立 T032 知识库并索引来源、条目和决策');initial=sha(owner)
git(owner,'push','-u','origin','main')
git(practice,'clone',remote.as_uri(),str(peer));prepare(peer,'知识库演练协作者')
git(peer,'switch','-c','docs/verify-pricing')
f=peer/'知识'/'19元与29元怎么算.md'
with f.open('a') as h:h.write('\n## 队友怎样核对\n\n先用 12 件检验是否达标，再用 13 件复算。12 × 7 = 84，低于 85；13 × 7 = 91，达到目标。核对后记录使用的成本与费率，下一次成本变化时重算。\n')
git(peer,'add','--',str(f.relative_to(peer)));git(peer,'commit','-m','给 19/29 元算例补上队友可复算的验收方法');feature=sha(peer)
git(peer,'push','-u','origin','docs/verify-pricing')
git(owner,'fetch','origin');assert git(owner,'diff','--name-only','main...origin/docs/verify-pricing').stdout.strip()
git(owner,'merge','--no-ff','origin/docs/verify-pricing','-m','合并经核对的知识条目');merged=sha(owner)
git(owner,'push','origin','main')
git(peer,'switch','main');git(peer,'pull','--ff-only','origin','main');assert sha(peer)==merged
fresh=practice/'fresh';git(practice,'clone',remote.as_uri(),str(fresh))
assert sha(fresh)==merged;check_links(fresh)
# 只把通过审核且两台工作副本都能看到的条目放入交付件。
shutil.copyfile(fresh/'知识'/'19元与29元怎么算.md',example/'知识'/'19元与29元怎么算.md')
for p in example.rglob('*'):
 if p.is_file():assert (fresh/p.relative_to(example)).read_bytes()==p.read_bytes()
# 在隔离练习分支演示撤回和冲突处理，主库保持已审核的状态。
git(peer,'switch','-c','practice/revert')
edit(peer,'9 元、包装','99 元、包装');git(peer,'commit','-am','演练用的错误成本')
git(peer,'revert','--no-edit','HEAD')
assert not git(peer,'diff','main','--','知识').stdout
git(peer,'switch','-c','practice/conflict-a','main');edit(peer,'9 元、包装','8 元、包装');git(peer,'commit','-am','模拟来源 A 更新')
git(peer,'switch','-c','practice/conflict-b','main');edit(peer,'9 元、包装','7 元、包装');git(peer,'commit','-am','模拟来源 B 更新')
c=git(peer,'merge','practice/conflict-a',ok=False);assert c.returncode==1 and git(peer,'diff','--name-only','--diff-filter=U').stdout.strip()
(peer/'知识'/'19元与29元怎么算.md').write_bytes((fresh/'知识'/'19元与29元怎么算.md').read_bytes())
git(peer,'add','--','知识');git(peer,'commit','-m','演练合并冲突解决，按演示原始成本核对')
assert not git(peer,'diff','main','--','知识').stdout
git(peer,'switch','main')
bundle=root/'T032-知识库历史.bundle';git(owner,'bundle','create',str(bundle),'main','refs/remotes/origin/docs/verify-pricing')
git(owner,'bundle','verify',str(bundle))
rest=practice/'restore';git(practice,'clone','-b','main',str(bundle),str(rest));assert sha(rest)==merged;check_links(rest)
check_links(root/'delivery'/'通用知识库模板')
record={'初始提交':initial,'协作分支':feature,'合并版本':merged,'第二份工作副本和全新克隆':sha(fresh),'从离线历史重新克隆':sha(rest)}
(root/'results.json').write_text(json.dumps(record,ensure_ascii=False,indent=2))
print(json.dumps(record,ensure_ascii=False))
