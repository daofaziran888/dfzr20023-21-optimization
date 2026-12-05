"""跨模块业务数据API：养殖区关联查询、预测规格、饲料匹配。"""
from __future__ import annotations

from fastapi import APIRouter

from app.services.aquafarm import AquafarmService
from app.services.feed_log import FeedLogService
from app.services.harvest import HarvestService
from app.services import hatchery as hatchery_service

router = APIRouter(prefix="/api/cross", tags=["跨模块业务"])

harvest_svc = HarvestService()
feed_svc = FeedLogService()
aquafarm_svc = AquafarmService()


@router.get("/harvest/predict/{zone}")
def predict_harvest_spec(zone: str) -> dict:
    """根据养殖区预估收获出塘规格。"""
    result = harvest_svc.predict_specification(zone)
    if result is None:
        return {"ok": False, "message": f"未找到养殖区 {zone} 或对应鱼苗记录"}
    return {"ok": True, "prediction": result}


@router.get("/feed/availability")
def feed_availability(feed_type: str = "") -> dict:
    """查询饲料库存与投喂匹配情况。"""
    if not feed_type:
        return {"ok": False, "message": "请提供饲料类型参数"}
    result = feed_svc.get_feed_availability(feed_type)
    return {"ok": True, "availability": result}


@router.get("/feed/history/{zone}")
def zone_feed_history(zone: str) -> dict:
    """查询指定养殖区的投喂历史。"""
    result = feed_svc.get_zone_feed_history(zone)
    return {"ok": True, "zone": zone, "feed_count": len(result), "feeds": result}


@router.get("/aquafarm/summary")
def aquafarm_summary() -> dict:
    """养殖区汇总信息。"""
    from app.store import store
    rows = store.rows("aquafarm")
    by_breed = {}
    for row in rows:
        breed = row.get("养殖品种", "未知")
        by_breed[breed] = by_breed.get(breed, 0) + 1
    return {
        "ok": True,
        "total_zones": len(rows),
        "confirmed": sum(1 for r in rows if r.get("status") == "已确认"),
        "by_breed": by_breed,
    }

@router.get("/hatchery/search")
def search_hatcheries(query: str = "", registry_no: str = "") -> dict:
    """来源苗场查询：按全称或检疫号定位苗批，同名苗场按登记主体区分。"""
    results = hatchery_service.search(query, registry_no=registry_no)
    return {
        "ok": True,
        "query": query,
        "total": len(results),
        "items": [
            {
                "id": row.get("id"),
                "registry_no": row.get("登记编号"),
                "full_name": row.get("苗场全称"),
                "short_name": row.get("苗场简称"),
                "quarantine_numbers": hatchery_service.quarantine_numbers_of(row),
                "files_complete": hatchery_service.files_complete(row),
                "status": row.get("status"),
            }
            for row in results
        ],
    }


@router.get("/hatchery/source")
def resolve_hatchery_source(
    query: str = "", registry_no: str = "", quarantine_no: str = "",
) -> dict:
    """鱼苗与收获共用的来源取数规则；归属不符直接返回 ok=false。"""
    if registry_no or quarantine_no:
        source, reason = hatchery_service.resolve_source(
            registry_no=registry_no or None,
            quarantine_no=quarantine_no or None,
        )
        if source is None:
            return {"ok": False, "message": reason}
        return {"ok": True, "source": hatchery_service.source_snapshot(source)}
    results = hatchery_service.search(query)
    if len(results) > 1:
        return {
            "ok": False,
            "message": "按简称命中多个正式登记主体，请按登记编号定位",
            "items": [
                {
                    "registry_no": hatchery_service.registry_of(row),
                    "full_name": row.get("苗场全称"),
                    "quarantine_numbers": hatchery_service.quarantine_numbers_of(row),
                }
                for row in results
            ],
        }
    if not results:
        return {"ok": False, "message": "来源苗场未登记"}
    return {"ok": True, "source": hatchery_service.source_snapshot(results[0])}


@router.get("/harvest/{entry_id}/source-check")
def harvest_source_check(entry_id: int) -> dict:
    """验收视图：确认资格、阻塞原因与归属争议的解决方。"""
    result = harvest_svc.source_check(entry_id)
    if result is None:
        return {"ok": False, "message": f"收获批次 {entry_id} 不存在"}
    return {"ok": True, "check": result}


@router.get("/harvest/{entry_id}/source-refresh")
def harvest_source_refresh(entry_id: int) -> dict:
    """刷新来源查询：已确认来源的回显与未确认来源的候选归属。"""
    result = harvest_svc.refresh_source(entry_id)
    if result is None:
        return {"ok": False, "message": f"收获批次 {entry_id} 不存在"}
    return result


@router.get("/harvest/nearby")
def harvest_nearby(
    quarantine_no: str = "", breed: str = "", quarantine: str = "",
) -> dict:
    """按检疫号查看附近同品种记录，区分原选用与更正后的正式苗场。"""
    cert = quarantine_no or quarantine
    if not cert:
        return {"ok": False, "message": "请提供检疫号参数 quarantine_no"}
    result = harvest_svc.nearby_same_breed(cert, breed)
    return {"ok": True, **result}
