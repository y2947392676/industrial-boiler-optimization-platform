"""Local administrator configuration; this is not an unauthenticated web API."""
from django.core.exceptions import ValidationError
from .models import Asset, DataSource, MeasurementPoint
from .service import IngestionError, valid_key


def configure_source(manifest):
    if not isinstance(manifest, dict) or not isinstance(manifest.get("source"), dict):
        raise IngestionError("source_configuration_required")
    raw = manifest["source"]
    key = valid_key(raw.get("key"))
    if raw.get("nature") not in DataSource.Nature.values:
        raise IngestionError("invalid_source_nature")
    values = {field: raw.get(field, "") for field in ("name", "nature", "origin_url", "license", "description")}
    values["metadata"] = raw.get("metadata", {})
    if not isinstance(values["metadata"], dict) or not values["name"]:
        raise IngestionError("invalid_source_metadata")
    source = DataSource.objects.filter(key=key).first()
    if source:
        if any(getattr(source, field) != value for field, value in values.items()):
            raise IngestionError("existing_source_configuration_differs", 409)
    else:
        source = DataSource(key=key, **values)
        source.full_clean()
        source.save()
    assets = {}
    definitions = manifest.get("assets", [])
    if not isinstance(definitions, list) or not definitions:
        raise IngestionError("asset_configuration_required")
    for raw in definitions:
        key = valid_key(raw.get("key"))
        if key in assets:
            raise IngestionError("duplicate_asset_key")
        asset, created = Asset.objects.get_or_create(source=source, key=key, defaults={"name": raw.get("name", ""), "kind": raw.get("kind", "")})
        if not created and (asset.name != raw.get("name", "") or asset.kind != raw.get("kind", "")):
            raise IngestionError("existing_asset_configuration_differs", 409)
        asset.full_clean()
        assets[key] = asset
    points = {}
    definitions = manifest.get("points", [])
    if not isinstance(definitions, list) or not definitions:
        raise IngestionError("point_configuration_required")
    for raw in definitions:
        key = valid_key(raw.get("key"))
        asset = assets.get(raw.get("asset_key"))
        if asset is None:
            raise IngestionError("unknown_asset")
        if key in points:
            raise IngestionError("duplicate_point_key")
        values = {"asset": asset, "name": raw.get("name", ""), "unit": raw.get("unit", "unknown"), "description": raw.get("description", "")}
        point, created = MeasurementPoint.objects.get_or_create(source=source, key=key, defaults=values)
        if not created and any(getattr(point, field) != value for field, value in values.items()):
            raise IngestionError("existing_point_configuration_differs", 409)
        point.full_clean()
        points[key] = point
    return source, points
