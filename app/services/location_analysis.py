import logging
import math
from typing import Optional, List, Dict
from sqlalchemy.orm import Session
from shapely.geometry import Point, Polygon
from app import models

logger = logging.getLogger(__name__)

class LocationAnalysisService:
    @staticmethod
    def analyze_position(db: Session, lat: float, lon: float) -> Dict:
        """
        Analiza una coordenada GPS usando el Perfil de Mapa ACTIVO.
        """
        point = Point(lon, lat)

        # 0. Buscar Perfil Activo
        active_profile = db.query(models.GeoProfile).filter(models.GeoProfile.is_active == True).first()

        result = {
            "in_school": False,
            "zone_name": "FUERA DE LA INSTITUCIÓN",
            "distance": None,
            "display": "FUERA"
        }

        if not active_profile:
            # Si no hay perfil activo, devolvemos crudo
            result["display"] = f"Lat: {lat}, Lon: {lon}"
            return result

        # 1. Obtener zonas del perfil activo
        zones = db.query(models.SchoolZone).filter(models.SchoolZone.profile_id == active_profile.id).all()
        master_perimeter = next((z for z in zones if z.is_master_perimeter), None)
        internal_zones = [z for z in zones if not z.is_master_perimeter]

        if not master_perimeter:
            result["display"] = f"Mapa Incompleto (Sin Perímetro Maestro)"
            return result

        try:
            # Validar si está dentro de la escuela
            coords = master_perimeter.coordinates
            if isinstance(coords, dict) and "coordinates" in coords:
                poly_coords = coords["coordinates"]
                if isinstance(poly_coords, list) and len(poly_coords) > 0:
                    if isinstance(poly_coords[0], list) and len(poly_coords[0]) > 0 and isinstance(poly_coords[0][0], list):
                        poly_coords = poly_coords[0]
                    master_poly = Polygon(poly_coords)
                    is_inside_master = master_poly.contains(point)
                    result["in_school"] = is_inside_master

                    if is_inside_master:
                        found_zone = None
                        for iz in internal_zones:
                            try:
                                iz_c = iz.coordinates.get("coordinates", []) if isinstance(iz.coordinates, dict) else []
                                if isinstance(iz_c, list) and len(iz_c) > 0 and isinstance(iz_c[0], list) and isinstance(iz_c[0][0], list):
                                    iz_c = iz_c[0]
                                iz_poly = Polygon(iz_c)
                                if iz_poly.contains(point):
                                    found_zone = iz.name
                                    break
                            except Exception:
                                continue

                        if found_zone:
                            result["zone_name"] = found_zone
                            result["display"] = f"DENTRO - Zona: {found_zone}"
                        else:
                            nearest_zone = LocationAnalysisService._get_nearest_zone(point, internal_zones)
                            if nearest_zone:
                                dist_m = LocationAnalysisService._haversine_distance(lat, lon, nearest_zone["lat"], nearest_zone["lon"])
                                result["zone_name"] = "Área Común"
                                result["display"] = f"DENTRO - Cerca de {nearest_zone['name']} ({int(dist_m)}m)"
                            else:
                                result["zone_name"] = "Área Común"
                                result["display"] = "DENTRO - Área Común"
                    else:
                        dist_m = LocationAnalysisService._haversine_distance(lat, lon, master_poly.centroid.y, master_poly.centroid.x)
                        result["display"] = f"FUERA - A {int(dist_m)}m de la Institución"
        except Exception as e:
            logger.debug("Error analizando posición geográfica GPS (%s, %s): %s", lat, lon, e)
            result["display"] = f"GPS: {lat:.5f}, {lon:.5f}"

        return result

    @staticmethod
    def _get_nearest_zone(point: Point, zones: List[models.SchoolZone]) -> Optional[Dict]:
        if not zones: return None
        min_dist = float('inf')
        nearest = None
        for z in zones:
            try:
                coords = z.coordinates.get("coordinates", []) if isinstance(z.coordinates, dict) else []
                if isinstance(coords, list) and len(coords) > 0 and isinstance(coords[0], list) and isinstance(coords[0][0], list):
                    coords = coords[0]
                poly = Polygon(coords)
                dist = point.distance(poly)
                if dist < min_dist:
                    min_dist = dist
                    nearest = { "name": z.name, "lat": poly.centroid.y, "lon": poly.centroid.x }
            except Exception:
                continue
        return nearest

    @staticmethod
    def _haversine_distance(lat1, lon1, lat2, lon2):
        R = 6371000
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        dphi = math.radians(lat2 - lat1)
        dlambda = math.radians(lon2 - lon1)
        a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
        return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))
