#!/usr/bin/env python3
"""M1 verification: required files/folders exist, vault templates parse, Python compiles.

Uses only the standard library + PyYAML so it can run before backend deps are installed.
"""
from __future__ import annotations

import py_compile
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

REQUIRED_FILES = [
    "SPEC.md",
    "README.md",
    ".gitignore",
    ".env.example",
    "docs/MILESTONES.md",
    "docs/SETUP.md",
    "docs/ARCHITECTURE.md",
    "docs/BACKUP.md",
    "docs/TESTING.md",
    ".github/workflows/ci.yml",
    ".github/workflows/e2e.yml",
    "backend/requirements.txt",
    "backend/requirements-ai.txt",
    "backend/pyproject.toml",
    "backend/app/__init__.py",
    "backend/app/config.py",
    "backend/app/main.py",
    "backend/app/models/schemas.py",
    "backend/app/services/vault.py",
    "backend/app/services/llm.py",
    "backend/app/services/terminology.py",
    "backend/app/services/whisper_svc.py",
    "backend/app/services/vector_store.py",
    "backend/app/services/graph_store.py",
    "backend/app/services/report_generator.py",
    "backend/app/services/calendar_sync.py",
    "backend/app/services/caldav_sync.py",
    "backend/app/services/pipeline.py",
    "backend/app/services/watcher.py",
    "backend/app/services/search.py",
    "backend/app/services/timeline.py",
    "backend/app/services/wallet_card.py",
    "backend/app/services/adherence.py",
    "backend/app/api/health.py",
    "backend/app/api/auth.py",
    "backend/app/api/ingest.py",
    "backend/app/api/graph.py",
    "backend/app/api/reports.py",
    "backend/app/api/calendar.py",
    "backend/app/api/media.py",
    "backend/app/api/notes.py",
    "backend/app/api/search.py",
    "backend/app/api/timeline.py",
    "backend/app/api/wallet_card.py",
    "backend/app/api/adherence.py",
    "backend/app/prompts/symptom_extract.md",
    "backend/app/prompts/vision_describe.md",
    "backend/app/prompts/relevance.md",
    "backend/app/prompts/report.md",
    "backend/tests/conftest.py",
    "backend/tests/test_llm_guard.py",
    "backend/tests/test_vault_and_terminology.py",
    "backend/tests/test_pipeline_and_watcher.py",
    "backend/tests/test_graph_and_calendar.py",
    "backend/tests/test_reports.py",
    "backend/tests/test_api.py",
    "backend/tests/test_no_cloud.py",
    "backend/tests/test_companions.py",
    "backend/tests/test_migrate.py",
    "backend/tests/test_critical_fixes.py",
    "backend/tests/test_majors_data.py",
    "backend/tests/test_majors_features.py",
    "backend/tests/test_majors_graph.py",
    "backend/tests/test_offline_and_ops.py",
    "backend/tests/test_session_auth.py",
    "backend/tests/test_report_images.py",
    "backend/tests/test_search.py",
    "backend/tests/test_caldav.py",
    "backend/tests/test_ics_export.py",
    "backend/tests/test_timeline.py",
    "backend/tests/test_wallet_card.py",
    "backend/tests/test_adherence.py",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/playwright.config.mjs",
    "frontend/e2e/healthvault.spec.ts",
    "frontend/tsconfig.json",
    "frontend/next.config.mjs",
    "frontend/tailwind.config.ts",
    "frontend/postcss.config.mjs",
    "frontend/app/layout.tsx",
    "frontend/app/page.tsx",
    "frontend/app/globals.css",
    "frontend/app/capture/page.tsx",
    "frontend/app/reports/page.tsx",
    "frontend/app/exam/page.tsx",
    "frontend/app/search/page.tsx",
    "frontend/app/timeline/page.tsx",
    "frontend/app/card/page.tsx",
    "frontend/app/adherence/page.tsx",
    "frontend/components/MindMap.tsx",
    "frontend/components/NodeDrawer.tsx",
    "frontend/components/CaptureLogger.tsx",
    "frontend/components/ReportsView.tsx",
    "frontend/components/ExamRoom.tsx",
    "frontend/components/SafeMarkdown.tsx",
    "frontend/components/HubToken.tsx",
    "frontend/components/VoiceRecorder.tsx",
    "frontend/components/CorrectionEditor.tsx",
    "frontend/components/OfflineCachePanel.tsx",
    "frontend/components/ReadingControls.tsx",
    "frontend/components/IdleLockManager.tsx",
    "frontend/components/ThemeToggle.tsx",
    "frontend/components/SearchBox.tsx",
    "frontend/components/SearchResults.tsx",
    "frontend/components/TimelineView.tsx",
    "frontend/components/WalletCardView.tsx",
    "frontend/components/AdherenceView.tsx",
    "frontend/lib/api.ts",
    "frontend/lib/offlineCache.ts",
    "frontend/lib/readingPrefs.ts",
    "frontend/lib/idleLock.ts",
    "frontend/lib/theme.ts",
    "frontend/lib/types.ts",
    "companions/mac_browser_sync.py",
    "companions/ios_shortcuts.md",
    "companions/launchd/com.healthvault.research-sync.plist",
    "companions/launchd/com.healthvault.backup.plist",
    "scripts/backup_vault.py",
    "scripts/backup_task.ps1",
    "scripts/smoke_local.py",
    "scripts/migrate_notion.py",
    "scripts/verify_structure.py",
    "scripts/install_windows.ps1",
    "scripts/install_mac.sh",
]

REQUIRED_DIRS = [
    "HealthVault/00_Inbox",
    "HealthVault/01_Symptoms",
    "HealthVault/02_Medications",
    "HealthVault/03_Media",
    "HealthVault/04_Research",
    "HealthVault/05_Providers",
    "HealthVault/06_Reports",
    "HealthVault/_system/templates",
]

TEMPLATE_FRONTMATTER = [
    "HealthVault/_system/templates/symptom.md",
    "HealthVault/_system/templates/medication.md",
    "HealthVault/_system/templates/provider.md",
    "HealthVault/_system/templates/research.md",
    "HealthVault/_system/templates/emergency_contacts.md",
]


def check_required() -> list[str]:
    problems: list[str] = []
    for rel in REQUIRED_FILES:
        if not (ROOT / rel).is_file():
            problems.append(f"missing file: {rel}")
    for rel in REQUIRED_DIRS:
        if not (ROOT / rel).is_dir():
            problems.append(f"missing directory: {rel}")
    return problems


def check_templates() -> list[str]:
    problems: list[str] = []
    for rel in TEMPLATE_FRONTMATTER:
        path = ROOT / rel
        if not path.is_file():
            problems.append(f"missing template: {rel}")
            continue
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---\n"):
            problems.append(f"{rel}: missing YAML frontmatter")
            continue
        try:
            _, front, _ = text.split("---", 2)
            meta = yaml.safe_load(front)
        except yaml.YAMLError as exc:
            problems.append(f"{rel}: invalid YAML frontmatter: {exc}")
            continue
        if not isinstance(meta, dict) or "type" not in meta or "id" not in meta:
            problems.append(f"{rel}: frontmatter must define id and type")
    return problems


def check_python_syntax() -> list[str]:
    problems: list[str] = []
    targets: list[Path] = list((ROOT / "backend" / "app").rglob("*.py"))
    targets += list((ROOT / "backend" / "tests").glob("*.py"))
    targets += list((ROOT / "companions").glob("*.py"))
    targets += list((ROOT / "scripts").glob("*.py"))
    for path in targets:
        try:
            py_compile.compile(str(path), doraise=True)
        except py_compile.PyCompileError as exc:
            problems.append(f"syntax error in {path.relative_to(ROOT)}: {exc}")
    return problems


def main() -> int:
    problems = check_required() + check_templates() + check_python_syntax()
    if problems:
        print("Structure verification FAILED:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("Structure verification OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
