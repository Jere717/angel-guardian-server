import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

with patch.dict(
    os.environ,
    {
        "TRIGGER_AUTH_TOKEN": "isolated-test-trigger-token-0123456789",
        "WEB_ADMIN_TOKEN": "isolated-test-web-admin-token-0123456789",
        "HOSTING_API_KEY": "isolated-test-hosting-api-key-0123456789",
        "DATABASE_URL": "sqlite://",
    },
):
    from app import main, models


VALID_MAP = {
    "format": "angel-guardian-map",
    "version": 1,
    "profile": {"name": "Mapa ensayo"},
    "zones": [
        {
            "name": "Predio",
            "is_master": True,
            "coordinates": {
                "type": "Polygon",
                "coordinates": [[[-71.6, -42.0], [-71.5, -42.0], [-71.5, -42.1], [-71.6, -42.0]]],
            },
        }
    ],
}


class GeoProfileBackupTests(unittest.TestCase):
    def test_map_import_route_is_registered_once(self):
        matching_routes = [
            route
            for route in main.app.routes
            if getattr(route, "path", None) == "/api/v1/geo/profiles/import"
            and "POST" in getattr(route, "methods", set())
        ]
        self.assertEqual(len(matching_routes), 1)

    def test_export_route_includes_versioned_profile_and_zone_data(self):
        profile = SimpleNamespace(id=7, name="Mapa principal")
        zone = SimpleNamespace(
            name="Predio",
            is_master_perimeter=True,
            coordinates=VALID_MAP["zones"][0]["coordinates"],
        )
        profile_query = MagicMock()
        profile_query.filter.return_value.one_or_none.return_value = profile
        zones_query = MagicMock()
        zones_query.filter.return_value.all.return_value = [zone]
        db = MagicMock()
        db.query.side_effect = [profile_query, zones_query]

        result = main.export_geo_profile(7, db=db, token="test")

        self.assertEqual(result["data"]["format"], "angel-guardian-map")
        self.assertEqual(result["data"]["version"], 1)
        self.assertEqual(result["data"]["profile"]["name"], "Mapa principal")
        self.assertEqual(result["data"]["zones"][0]["name"], "Predio")
        zones_query.filter.assert_called_once()
        self.assertEqual(
            str(zones_query.filter.call_args.args[0]),
            str(models.SchoolZone.profile_id == 7),
        )

    def test_import_adds_new_active_profile_without_deleting_old_zones(self):
        db = MagicMock()
        db.add.side_effect = lambda value: setattr(value, "id", 42) if isinstance(value, models.GeoProfile) else None

        result = main.import_geo_profile(VALID_MAP, db=db, token="test")

        self.assertEqual(result["data"]["id"], 42)
        self.assertEqual(result["data"]["zones"], 1)
        db.query.assert_called_once_with(models.GeoProfile)
        db.query.return_value.update.assert_called_once_with(
            {models.GeoProfile.is_active: False}
        )
        db.add.assert_any_call(unittest.mock.ANY)
        self.assertTrue(any(isinstance(call.args[0], models.SchoolZone) for call in db.add.call_args_list))
        db.commit.assert_called_once()
        db.rollback.assert_not_called()

    def test_import_rejects_bad_geometry_before_database_changes(self):
        invalid_map = {
            **VALID_MAP,
            "zones": [
                {
                    **VALID_MAP["zones"][0],
                    "coordinates": {"type": "Point", "coordinates": [-71.6, -42.0]},
                }
            ],
        }
        db = MagicMock()

        with self.assertRaisesRegex(main.HTTPException, "geometría"):
            main.import_geo_profile(invalid_map, db=db, token="test")

        db.query.assert_not_called()
        db.add.assert_not_called()

    def test_import_rejects_unclosed_polygon_ring(self):
        invalid_map = {
            **VALID_MAP,
            "zones": [
                {
                    **VALID_MAP["zones"][0],
                    "coordinates": {
                        "type": "Polygon",
                        "coordinates": [[[-71.6, -42.0], [-71.5, -42.0], [-71.5, -42.1], [-71.4, -42.1]]],
                    },
                }
            ],
        }
        with self.assertRaisesRegex(main.HTTPException, "geometría"):
            main._validate_tactical_map(invalid_map)

    def test_editor_exposes_profile_import_and_export_controls(self):
        editor = Path(__file__).resolve().parents[1] / "static" / "map_editor.html"
        content = editor.read_text(encoding="utf-8")
        self.assertIn("EXPORTAR PERFIL A ARCHIVO", content)
        self.assertIn("IMPORTAR COMO NUEVO PERFIL", content)
        self.assertIn("geo/profiles/import", content)
        self.assertIn("geo/profiles/${selectedProfileId}/export", content)


if __name__ == "__main__":
    unittest.main()
