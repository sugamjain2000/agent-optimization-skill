"""Shared Google UI Modules DOM inspection helper for browser verification."""

from __future__ import annotations

from typing import Any


def read_uim_tool_history(page: Any) -> list[dict[str, str]]:
    """Read visible tool outcome cards from `<agent-assist-companion-agent>`.

    Clicks the UIM `Tool history` mode button and maps `companion-agent-tool`
    item classes (`completed`, `error`, `in-progress`, `not-loading`) to
    normalized status labels.
    """
    page.locator('agent-assist-companion-agent [data-test-id="mode-button"]').filter(
        has_text="Tool history"
    ).click()
    history = page.locator("companion-agent-tool-history")
    history.wait_for(state="visible")
    records: list[dict[str, str]] = []
    for row in history.locator("companion-agent-tool").all():
        item = row.locator(".tool-item")
        classes = set((item.get_attribute("class") or "").split())
        state = next(
            (
                value
                for key, value in (
                    ("completed", "completed"),
                    ("error", "failed"),
                    ("in-progress", "running"),
                    ("not-loading", "needs confirmation"),
                )
                if key in classes
            ),
            None,
        )
        if state is not None:
            records.append(
                {
                    "name": row.locator(".tool-name").inner_text().strip(),
                    "state": state,
                }
            )
    return records
