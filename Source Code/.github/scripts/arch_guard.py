"""Architecture guard: enforces the CLAUDE.md "non-negotiable rules" that can be checked mechanically.

Run from the repository root:  python .github/scripts/arch_guard.py
Exits 1 and prints every violation (file:line) when a rule is broken.

Rules:
  R2  Lead status changes only through app.core.lead_state.transition(...): no `lead.status = ...`.
  R3  LLM SDKs are imported only inside app/adapters/llm/.
  R4  Business code does not import concrete adapters (use app.adapters.registry).
      Existing cases are listed in R4_KNOWN; the gate fails only on NEW ones. Remove an entry once fixed.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

APP = Path("backend/app")

LLM_SDKS = r"(openai|anthropic|google\.generativeai|google\.genai|litellm|groq|mistralai|cohere|ollama)"
R3_IMPORT = re.compile(rf"^\s*(import|from)\s+{LLM_SDKS}\b")
R2_ASSIGN = re.compile(r"\blead\w*\.status\s*=(?!=)")
R4_IMPORT = re.compile(r"^\s*(from|import)\s+app\.adapters\.(channels|search|enrichment|notify|llm)\.(\w+)")
R4_ALLOWED_MODULES = {"base"}  # interfaces / shared types, not concrete adapters

# Paths that may break a rule, with the reason.
R2_EXEMPT = ("backend/app/core/lead_state.py", "backend/app/mock_api/")  # the helper itself; in-memory demo API
R3_EXEMPT = ("backend/app/adapters/llm/",)
R4_EXEMPT = ("backend/app/adapters/",)

# Known R4 cases when the gate was introduced (file, imported module). Do not add to this list:
# route new code through app.adapters.registry instead.
R4_KNOWN = {
    ("backend/app/services/search_registry.py", "app.adapters.search.google_places"),
    ("backend/app/services/search_registry.py", "app.adapters.search.live_sources"),
    ("backend/app/services/llm_registry.py", "app.adapters.llm.openai_compatible"),
    ("backend/app/api/webhooks_whatsapp.py", "app.adapters.channels.whatsapp_cloud"),
    ("backend/app/api/channels.py", "app.adapters.channels.waha"),
}


def main() -> int:
    errors: list[str] = []
    seen_known: set[tuple[str, str]] = set()
    for path in sorted(APP.rglob("*.py")):
        rel = path.as_posix()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            code = line.split("#", 1)[0]
            if R3_IMPORT.search(code) and not rel.startswith(R3_EXEMPT):
                errors.append(f"{rel}:{lineno}: R3 LLM SDK imported outside app/adapters/llm -> use app.agents.llm")
            if R2_ASSIGN.search(code) and not rel.startswith(R2_EXEMPT):
                errors.append(f"{rel}:{lineno}: R2 lead status assigned directly -> use lead_state.transition()")
            m = R4_IMPORT.search(code)
            if m and m.group(3) not in R4_ALLOWED_MODULES and not rel.startswith(R4_EXEMPT):
                module = f"app.adapters.{m.group(2)}.{m.group(3)}"
                if (rel, module) in R4_KNOWN:
                    seen_known.add((rel, module))
                else:
                    errors.append(
                        f"{rel}:{lineno}: R4 concrete adapter {module} imported -> use app.adapters.registry"
                    )

    for rel, module in sorted(R4_KNOWN - seen_known):
        print(f"note: {rel} no longer imports {module}; remove it from R4_KNOWN in .github/scripts/arch_guard.py")

    if errors:
        print("Architecture rules broken (see CLAUDE.md -> Non-negotiable rules):")
        print("\n".join(f"  {e}" for e in errors))
        return 1
    print(f"Architecture guard passed ({len(R4_KNOWN)} known R4 exceptions).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
