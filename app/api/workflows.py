import sqlite3

from fastapi import APIRouter, Request

from app.core.access import enhancement_allowed, is_open_lan, is_team, tool_allowed
from app.core import access, budgets, team, team_tools
from app.core.config import load_config
from app.core.public_config import build_public_config

router = APIRouter()


@router.get("/api/workflows")
def get_workflows(request: Request):
    # Never hand the browser a config-shaped object. The admin configuration can
    # grow secrets/operational fields without accidentally exposing them here.
    config = load_config()
    if is_open_lan():
        config = {**config, "tools": [tool for tool in config.get("tools", []) if tool_allowed(tool)]}
    team_budget = None
    tool_prices = {}
    raw_tools_by_id = {}
    if is_team():
        user = team.request_user(request)
        tools = config.get("tools", [])
        raw_tools_by_id = {tool.get("id"): tool for tool in tools if isinstance(tool, dict) and tool.get("id")}
        with access.job_db() as connection:
            connection.execute("BEGIN")
            allowed = team_tools.available_tools(connection, user["id"], set(raw_tools_by_id))
            try:
                month = budgets.month_key()
                own, _ = budgets.account_usage(connection, month, user["id"])
                team_budget = {
                    "remainingMicros": own["remaining_micros"],
                    "limitMicros": own["limit_micros"],
                    "role": user["role"],
                }
                tool_prices = {
                    row["tool_id"]: row
                    for row in connection.execute("SELECT tool_id, price_key, estimate_micros FROM team_tool_prices")
                }
            except sqlite3.OperationalError:
                pass
        config = {**config, "tools": [tool for tool in tools if tool.get("id") in allowed]}
    public = build_public_config(config)
    if team_budget is not None:
        public["teamBudget"] = team_budget
        for item in public["tools"]:
            if item.get("provider", "comfyui") != "comfyui":
                raw_tool = raw_tools_by_id.get(item["id"], {})
                rate = tool_prices.get(item["id"])
                estimate = rate["estimate_micros"] if rate and rate["price_key"] == budgets.price_key(raw_tool) else None
                item["estimateMicros"] = estimate
                item["needsEstimate"] = estimate is None
    if not enhancement_allowed(config.get("llm")):
        public["llmEnabled"] = False
    return public
