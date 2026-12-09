"""Talk to JARVIS in the terminal. Approvals that will later go to your
phone are asked here: y/n for a tap, typing "yes" for a fingerprint.

    python -m brain.cli
"""
from __future__ import annotations

import asyncio
import json
import uuid

from dotenv import load_dotenv
from langgraph.types import Command

from brain.graph import build_graph, new_turn
from brain.llm import LLM
from brain.policy import PolicyEngine
from brain.tools import ROOT, ToolHub
from brain.vault import Vault, default_store
from mcp_servers.pc_control.actions import PcActions
from mcp_servers.pc_control.os_layer import DryRunPlatform


def ask_approval(items: list[dict]) -> dict[str, bool]:
    answers: dict[str, bool] = {}
    for it in items:
        args = json.dumps(it["args"], ensure_ascii=False)
        print(f"\n  ! {it['tool']} {args}\n     why: {it['reason']}")
        if it["needs"] == "fingerprint":
            ok = input("     High-risk. Type 'yes' to allow: ").strip().lower() == "yes"
        else:
            ok = input("     Allow? [y/N]: ").strip().lower() in ("y", "yes", "ha", "haan")
        answers[str(it["index"])] = ok
    return answers


async def run() -> None:
    load_dotenv(ROOT / ".env")
    llm = LLM(lookup=Vault(default_store()))
    if llm.roles:
        print(f"Models ready for roles: {', '.join(llm.roles)}")
    else:
        print("[no LLM] add a key in the desktop app's Settings (or fill .env).\nReflex commands still work (lock, volume 30, vs code khulo...).")

    hub = await ToolHub().start()
    policy = PolicyEngine.from_yaml(ROOT / "config" / "tiers.yaml")
    apps = PcActions(DryRunPlatform())  # only used to resolve app names for reflex
    graph = build_graph(llm, hub, policy, resolve_app=apps.resolve_app)

    session_id = uuid.uuid4().hex[:12]
    config = {"configurable": {"thread_id": session_id}}
    print(f"JARVIS ready ({len(hub.names)} tools). Type /quit to exit.\n")
    try:
        while True:
            text = (await asyncio.to_thread(input, "you> ")).strip()
            if not text:
                continue
            if text in ("/quit", "/exit"):
                break
            out = await graph.ainvoke(new_turn(text, session_id), config)
            while "__interrupt__" in out:
                request = out["__interrupt__"][0].value
                answers = await asyncio.to_thread(ask_approval, request["items"])
                out = await graph.ainvoke(Command(resume=answers), config)
            print(f"jarvis> {out.get('reply', '')}\n")
    finally:
        await hub.close()


def main() -> None:
    try:
        asyncio.run(run())
    except (KeyboardInterrupt, EOFError):
        print()


if __name__ == "__main__":
    main()
