from pathlib import Path

from fastapi import HTTPException

from app.core import database, team


_PERIOD_FILTERS = {
    "all": "",
    "today": "WHERE date(timestamp) = date('now')",
    "weekly": "WHERE timestamp >= datetime('now', '-7 days')",
    "monthly": "WHERE timestamp >= datetime('now', '-1 month')",
    "quarterly": "WHERE timestamp >= datetime('now', '-3 months')",
    "yearly": "WHERE timestamp >= datetime('now', '-1 year')",
}


def period_filter(period):
    if period not in _PERIOD_FILTERS:
        raise HTTPException(400, f"Invalid period: {period}. Valid: {', '.join(_PERIOD_FILTERS)}")
    return _PERIOD_FILTERS[period]


_LINKED_ACCOUNT = """JOIN team_users u ON u.id=g.owner_id AND u.removed=0
    WHERE l.user_id=g.owner_id AND l.provider=g.provider"""


def team_activity(connection, user_id, *, query, period, page):
    date_filter = period_filter(period) or "WHERE 1 = 1"
    usage_path = Path(database.get_db_path()).resolve().as_uri() + "?mode=ro"
    connection.execute("ATTACH DATABASE ? AS analytics_usage", (usage_path,))
    connection.execute("BEGIN")
    staff = team.require_active(connection, user_id, "owner", "operator")
    page_size = 24
    rows = connection.execute(f"""WITH logs AS (
        SELECT id, timestamp, tool_id, COALESCE(provider, 'comfyui') AS provider, model,
               COALESCE(status, 'queued') AS status, prompt_id, user_id, generation_id
        FROM analytics_usage.usage WHERE prompt_id IS NULL OR id IN (
            SELECT MAX(id) FROM analytics_usage.usage WHERE prompt_id IS NOT NULL GROUP BY prompt_id
        )
    ), links AS (
        SELECT g.id, l.id AS log_id FROM logs l
        JOIN generation_access g ON g.id=COALESCE(l.generation_id, l.prompt_id)
        {_LINKED_ACCOUNT}
        UNION ALL
        SELECT g.id, l.id FROM logs l JOIN generation_access g ON g.prompt_id=l.prompt_id
        {_LINKED_ACCOUNT} AND l.generation_id IS NULL AND g.id<>l.prompt_id
    ), latest_links AS (
        SELECT id, MAX(log_id) AS log_id FROM links GROUP BY id
    ), activity AS (
        SELECT g.id, l.id AS log_id, u.id AS user_id, u.handle, g.tool_id, g.provider, l.model,
               g.created, datetime(g.created, 'unixepoch') AS timestamp, g.status, g.output_type
        FROM generation_access g JOIN team_users u ON u.id=g.owner_id
        LEFT JOIN latest_links linked ON linked.id=g.id
        LEFT JOIN logs l ON l.id=linked.log_id
        WHERE g.purge_at IS NULL AND u.removed=0 AND (:owner OR u.role='member' OR u.id=:user_id)
        UNION ALL
        SELECT NULL, l.id, u.id, u.handle, l.tool_id, l.provider, l.model,
               CAST(strftime('%s', l.timestamp) AS INTEGER), l.timestamp, l.status, NULL
        FROM logs l LEFT JOIN team_users u ON u.id=l.user_id AND u.removed=0
        WHERE :owner AND l.id NOT IN (SELECT log_id FROM links)
    )
    SELECT id, log_id, user_id, handle, tool_id, provider, model, created, status, output_type FROM activity
    {date_filter} AND (:query='' OR instr(handle, :query) > 0)
    ORDER BY created DESC, log_id DESC, id DESC LIMIT :limit OFFSET :offset""",
        {"owner": staff["role"] == "owner", "user_id": user_id, "query": query.strip().lower(),
         "limit": page_size + 1, "offset": (page - 1) * page_size}).fetchall()
    return {"jobs": [dict(row) for row in rows[:page_size]], "has_more": len(rows) > page_size}
