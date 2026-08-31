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

        # Validar si está dentro de la escuela
        master_poly = Polygon(master_perimeter.coordinates["coordinates"][0])
        is_inside_master = master_poly.contains(point)
        result["in_school"] = is_inside_master

        if is_inside_master:
            # Buscar zona interna específica
            found_zone = None
            for iz in internal_zones:
                iz_poly = Polygon(iz.coordinates["coordinates"][0])
                if iz_poly.contains(point):
                    found_zone = iz.name
                    break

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

        return result

    @staticmethod
    def _get_nearest_zone(point: Point, zones: List[models.SchoolZone]) -> Optional[Dict]:
        if not zones: return None
        min_dist = float('inf')
        nearest = None
        for z in zones:
            poly = Polygon(z.coordinates["coordinates"][0])
            dist = point.distance(poly)
            if dist < min_dist:
                min_dist = dist
                nearest = { "name": z.name, "lat": poly.centroid.y, "lon": poly.centroid.x }
        return nearest

    @staticmethod
    def _haversine_distance(lat1, lon1, lat2, lon2):
        R = 6371000
        phi1, phi2 = math.radians(lat1), math.radians(lat2)
        dphi = math.radians(lat2 - lat1)
        dlambda = math.radians(lon2 - lon1)
        a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
        return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))
