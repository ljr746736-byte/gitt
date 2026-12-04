import argparse
import json
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from engine import calculate, market_evidence
from explain import explain


class State(TypedDict, total=False):
    case: str
    source: str
    model: str
    cost: int
    stock: int
    observations: dict
    plan: dict
    explanation: dict
    decision: str


def approve(state):
    decision = interrupt({"plan": state["plan"], "explanation": state["explanation"]})
    if decision not in ("accept", "reject"):
        raise ValueError("确认值应为 accept 或 reject")
    return {"decision": decision}


def build(checkpoints):
    graph = StateGraph(State)
    graph.add_node("read_market", lambda s: {"observations": market_evidence(s["source"])})
    graph.add_node("compute", lambda s: {"plan": calculate(s["case"], s["observations"],
                                                           s["cost"], s["stock"])})
    graph.add_node("explain_basis", lambda s: {"explanation": explain(s["plan"], s["model"])})
    graph.add_node("approval", approve)
    for a, b in [(START, "read_market"), ("read_market", "compute"), ("compute", "explain_basis"),
                 ("explain_basis", "approval"), ("approval", END)]:
        graph.add_edge(a, b)
    return graph.compile(checkpointer=checkpoints)


def run(db, run_id, start=None, decision=None):
    """单操作员演示。相同 run_id 不能覆盖历史，重复确认不会再次执行。"""
    config = {"configurable": {"thread_id": run_id}}
    with SqliteSaver.from_conn_string(db) as store:
        app = build(store)
        snapshot = app.get_state(config)
        if start is not None:
            if snapshot.values:
                raise ValueError("该编号已存在，请用新的编号，或查看原记录")
            app.invoke(start, config)
        elif not snapshot.values:
            raise ValueError("未找到这个编号")
        elif decision and snapshot.next:
            app.invoke(Command(resume=decision), config)
        elif decision and decision != snapshot.values.get("decision"):
            raise ValueError("该记录已完成，不能改写审批结果")
        saved = app.get_state(config)
        return {"run_id": run_id, "status": "awaiting_approval" if saved.next else "closed",
                "market": saved.values["observations"], "plan": saved.values["plan"],
                "explanation": saved.values["explanation"], "decision": saved.values.get("decision"),
                "shop_price_written": False}


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=["start", "show", "accept", "reject"])
    cli.add_argument("--id", required=True)
    cli.add_argument("--db", default="pricepilot-demo.sqlite")
    cli.add_argument("--case", choices=["cold", "sparse", "review", "cooldown"], default="cold")
    cli.add_argument("--source", choices=["fixture", "timeout", "429"], default="fixture")
    cli.add_argument("--model", choices=["offline", "mock", "model429", "badjson", "badtool", "live"],
                     default="offline")
    cli.add_argument("--cost", type=int, default=1200, help="单件变动成本（分）")
    cli.add_argument("--stock", type=int, default=30, help="可售件数")
    args = cli.parse_args()
    settings = {k: getattr(args, k) for k in ("case", "model", "source", "cost", "stock")}
    try:
        output = run(args.db, args.id, settings if args.action == "start" else None,
                     args.action if args.action in ("accept", "reject") else None)
        print(json.dumps(output, ensure_ascii=False, indent=2))
    except ValueError as exc:
        cli.exit(2, str(exc) + "\n")
