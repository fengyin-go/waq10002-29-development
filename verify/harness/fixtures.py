"""合成本地试验档生成器。

每份试验档是一个可直接注入浏览器 localStorage（键 pipeline-patrol:entries）的 JSON：
- 巡检路线 RT-B051（甲，S-A、S-X）与 RT-B052（乙，S-X、S-B），同一模拟时段 T01；
- 廊道上报台账含：甲 S-A(T01)、乙 S-B(T01)、甲 S-X(T01) 三条本批已上报，
  以及 T02 时段同名 S-X 已确认记录（跨时段干扰项）；
- 每份含 8000 条与本批巡检无关的清管归档 PIG-ARCH-000001..008000。

strict 变体去掉甲的 T01 S-X，只留 T02 干扰项，用于验证「首次仍待确认 → 乙补办 → 同原路线继续确认」。
"""
from __future__ import annotations

import json
from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures"
PIG_COUNT = 8000


def pigging_rows(count: int = PIG_COUNT) -> list[dict]:
    rows: list[dict] = []
    for i in range(1, count + 1):
        no = f"PIG-ARCH-{i:06d}"
        rows.append(
            {
                "id": i,
                "status": "已确认" if i % 3 != 0 else "待确认",
                "pending": i % 3 == 0,
                "abnormal": False,
                "清管器编号": no,
                "收发站名称": f"清管归档站-{i % 40:02d}",
                "运行时刻": f"2026-11-{(i % 28) + 1:02d} {8 + (i % 10):02d}:{i % 60:02d}",
                "登记编号": no,
                "负责人": f"清管归档班长-{i % 12:02d}",
                "生效版本": "ARCH-2026",
                "附注": "清管归档，与本批巡检无关",
            }
        )
    return rows


def route_row(route_id: int, no: str, name: str, covers: str, owner: str) -> dict:
    return {
        "id": route_id,
        "status": "待确认",
        "pending": True,
        "abnormal": False,
        "路线名称": name,
        "覆盖区段": covers,
        "巡检频次": "模拟时段内每日一次",
        "登记编号": no,
        "负责人": owner,
        "生效版本": "V2026-T01",
        "附注": f"{name}原单 {no}，合成试验档",
    }


def report_row(
    report_id: int,
    report_no: str,
    corridor: str,
    period: str,
    route_no: str,
    route_name: str,
    party: str,
    status: str = "已上报",
    reported_at: str = "2026-12-09 09:12:00",
) -> dict:
    return {
        "id": report_id,
        "status": status,
        "pending": False,
        "abnormal": False,
        "reportNo": report_no,
        "corridorNo": corridor,
        "period": period,
        "routeNo": route_no,
        "routeName": route_name,
        "party": party,
        "reporter": "经办人·林办理",
        "reportedAt": reported_at,
        "source": "经办人上报",
        "note": "合成试验档廊道上报记录",
    }


def adopt_reports() -> list[dict]:
    return [
        report_row(1, "CR-T01-RT-B051-S-A", "S-A", "T01", "RT-B051", "甲路线", "甲"),
        report_row(2, "CR-T01-RT-B052-S-B", "S-B", "T01", "RT-B052", "乙路线", "乙"),
        report_row(3, "CR-T01-RT-B051-S-X", "S-X", "T01", "RT-B051", "甲路线", "甲"),
        report_row(
            4,
            "CR-T02-RT-B051-S-X",
            "S-X",
            "T02",
            "RT-B051",
            "甲路线",
            "甲",
            status="已确认",
            reported_at="2026-11-20 10:05:00",
        ),
    ]


def strict_reports() -> list[dict]:
    return [
        report_row(1, "CR-T01-RT-B051-S-A", "S-A", "T01", "RT-B051", "甲路线", "甲"),
        report_row(2, "CR-T01-RT-B052-S-B", "S-B", "T01", "RT-B052", "乙路线", "乙"),
        report_row(
            3,
            "CR-T02-RT-B051-S-X",
            "S-X",
            "T02",
            "RT-B051",
            "甲路线",
            "甲",
            status="已确认",
            reported_at="2026-11-20 10:05:00",
        ),
    ]


def build_archive(variant: str = "adopt", archive_tag: str = "PERF-1") -> dict:
    if variant == "adopt":
        reports = adopt_reports()
    elif variant == "strict":
        reports = strict_reports()
    else:
        raise ValueError(f"未知试验档变体: {variant}")

    return {
        # 巡检路线原单：两张原路线在 T01 共用公共段 S-X。
        "patrol": [
            route_row(1, "RT-B051", "甲路线", "S-A、S-X", "甲路线负责人"),
            route_row(2, "RT-B052", "乙路线", "S-X、S-B", "乙路线负责人"),
        ],
        # 8000 条清管归档，均与本批巡检无关。
        "pigging": pigging_rows(),
        # 廊道上报实际结果台账（随试验档注入；应用运行期新增写入分片键）。
        "corridorReport": reports,
        # 本批功能的三个分片在试验档里初始为空。
        "patrolBatch": [],
        "patrolTodo": [],
        "patrolCoverage": [],
        "patrolState": [
            {
                "id": 1,
                "status": "",
                "pending": False,
                "abnormal": False,
                "currentPeriod": "T01",
                "archiveTag": archive_tag,
            }
        ],
    }


def write_fixtures() -> list[Path]:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for index in (1, 2, 3):
        path = FIXTURE_DIR / f"archive-perf-{index}.json"
        path.write_text(
            json.dumps(build_archive("adopt", f"PERF-{index}"), ensure_ascii=False),
            encoding="utf-8",
        )
        written.append(path)
    strict_path = FIXTURE_DIR / "archive-strict.json"
    strict_path.write_text(
        json.dumps(build_archive("strict", "STRICT"), ensure_ascii=False),
        encoding="utf-8",
    )
    written.append(strict_path)
    return written


if __name__ == "__main__":
    for path in write_fixtures():
        size_kb = path.stat().st_size // 1024
        data = json.loads(path.read_text(encoding="utf-8"))
        print(f"{path.name}: {size_kb} KB, pigging={len(data['pigging'])}, reports={len(data['corridorReport'])}")
