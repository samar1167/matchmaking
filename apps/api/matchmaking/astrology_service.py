import logging
import profile
import random
import requests
import jwt
from datetime import datetime, timezone, timedelta, time
import json
import zoneinfo
from urllib.parse import urljoin

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from .searie.payload import normalize_lustr_result

try:
    from timezonefinder import TimezoneFinder
except ImportError:  # pragma: no cover - dependency is optional at import time
    TimezoneFinder = None

logger = logging.getLogger(__name__)


def lustr_parameter_scores(api_response):
    """Read report scores from a stored Lustr result."""
    if not isinstance(api_response, dict) or api_response.get('chart_type') not in ('T', 'NT'):
        return None

    scores = api_response.get('scores')
    if not isinstance(scores, dict):
        return None
    timed = api_response['chart_type'] == 'T'
    untimed_summary = (api_response.get('dilaanu') or {}).get('summaryNoTime')
    untimed_durability = untimed_summary.get('durability') if isinstance(untimed_summary, dict) else None
    return {
        'compatibility': (
            scores.get('core_connection', {}).get('total_percent') if timed
            else scores.get('compatibility')
        ),
        'durability': untimed_durability if timed else scores.get('durability'),
        'chemistry': scores.get('chemistry'),
        'sizzle': scores.get('sizzle', {}).get('raw'),
        'destiny': scores.get('karmic_glue', {}).get('percent'),
        'friendship': scores.get('habits_schedules'),
        'waity': scores.get('waity'),
        'obstacles': scores.get('obstacles', {}).get('breakup_meter'),
    }


class AstrologyService:
    EMAIL = getattr(settings, 'DILAANU_EMAIL', '')
    BASE_URL  = getattr(settings, 'DILAANU_BASE_URL', '')
    PUBLIC_KEY = getattr(settings, 'DILAANU_PUBLIC_KEY', '')
    SECRET_KEY  = getattr(settings, 'DILAANU_SECRET_KEY', '')

    TIMEOUT = 15
    _timezone_finder = TimezoneFinder() if TimezoneFinder else None

    @classmethod
    def _get_setting(cls, name: str) -> str:
        return (getattr(settings, name, '') or '').strip()

    @classmethod
    def _get_base_url(cls) -> str:
        base_url = cls._get_setting('DILAANU_BASE_URL').rstrip('/')
        if not base_url:
            raise ImproperlyConfigured("DILAANU_BASE_URL is not configured")
        if not base_url.startswith(('http://', 'https://')):
            raise ImproperlyConfigured(
                "DILAANU_BASE_URL must include http:// or https://"
            )
        return base_url

    @classmethod
    def get_compatibility(cls, user_profile, target):
        user_birth = cls._birth_data(user_profile)
        target_birth = cls._birth_data(target)

        response_data = cls._call_api(user_birth, target_birth)
        birth_time_known = {
            'user': not user_birth['timeUnknown'],
            'match': not target_birth['timeUnknown'],
        }
        compatibility = cls._get_lustr_compatibility_data(
            response_data, target_birth['id'], timed=all(birth_time_known.values()),
        )
        if compatibility is not None:
            compatibility['api_response']['birth_time_known'] = birth_time_known
        return compatibility

    @classmethod
    def _generate_token(cls):
        now = datetime.now(timezone.utc)
        base_url = cls._get_base_url()
        email = cls._get_setting('DILAANU_EMAIL')
        secret_key = cls._get_setting('DILAANU_SECRET_KEY')
        payload = {
            'iss': base_url,
            'sub': email,
            'exp': now + timedelta(minutes=5),
            'iat': now
        }
        return jwt.encode(payload, secret_key, algorithm='HS256')

    @classmethod
    def _generate_tz_offset(cls, timezone):
        tz = zoneinfo.ZoneInfo(timezone)
        offset = tz.utcoffset(datetime.now(tz))
        hours = int(offset.total_seconds() / 3600)
        return hours + (0.5 if offset.total_seconds() % 3600 else 0)
    
    @classmethod
    def _get_utc_offset(cls, timezone_name: str, dt: datetime = None):
        if dt is None:
            dt = datetime.now(timezone.utc)

        local_dt = dt.astimezone(zoneinfo.ZoneInfo(timezone_name))
        offset_timedelta = local_dt.utcoffset()
        offset_seconds = offset_timedelta.total_seconds()
        return offset_seconds / 3600

    @classmethod
    def _get_timezone_name(cls, latitude=None, longitude=None, fallback_timezone=None):
        timezone_name = fallback_timezone or 'UTC'

        if latitude is None or longitude is None:
            return timezone_name

        try:
            lat = float(latitude)
            lng = float(longitude)
        except (TypeError, ValueError):
            return timezone_name

        if cls._timezone_finder is None:
            return timezone_name

        return cls._timezone_finder.timezone_at(lat=lat, lng=lng) or timezone_name

    @classmethod
    def _is_valid_time(cls, t):
        if t is None:
            return False
        return not (t.hour == 0 and t.minute == 0 and t.second == 0)
    
    @classmethod
    def _combine_date_time(cls, d, t):
        if t is None or (t.hour == 0 and t.minute == 0 and t.second == 0):
            return datetime.combine(d, time(12, 0, 0)) #default to mid day
        return datetime.combine(d, t)

    @classmethod
    def _birth_data(cls, profile):
        return {
            'id': 'match'+str(random.randint(1000,9999)),
            'bdatetime': cls._combine_date_time(profile.date_of_birth, profile.time_of_birth).strftime('%Y-%m-%d %H:%M:%S'),
            'blat': profile.latitude or 0, 
            'blon': profile.longitude or 0,
            'tz': cls._get_utc_offset(profile.timezone) if profile.timezone else 0,
            'timeUnknown': (not cls._is_valid_time(profile.time_of_birth)) #TODO change it to long lat based time unknown
        }

    @classmethod
    def make_request(cls, endpoint: str, data):
        """Make authenticated API request with error handling"""
        try:
            token = cls._generate_token()
            headers = {
                'Authorization': f'Bearer {token}',
                'Public-Key': cls._get_setting('DILAANU_PUBLIC_KEY'),
                'Content-Type': 'application/json'
            }
            url = urljoin(f"{cls._get_base_url()}/", f"api/{endpoint.lstrip('/')}")
            
            response = requests.post(url, json=data, headers=headers, timeout=30)
            
            if response.ok:
                return response
            else:
                # Log error details
                try:
                    error_json = response.json()
                    logger.error(f"API error {response.status_code}: {error_json}")
                except:
                    logger.error(f"API error {response.status_code}: {response.text}")
                return response
                
        except requests.exceptions.Timeout:
            logger.error(f"Request timeout for endpoint {endpoint}")
            raise Exception("API request timeout")
        except requests.exceptions.ConnectionError:
            logger.error(f"Connection error for endpoint {endpoint}")
            raise Exception("API connection failed")
        except ImproperlyConfigured as e:
            logger.error(f"Dilaanu API configuration error: {e}")
            raise Exception(str(e))
        except requests.exceptions.RequestException as e:
            logger.error(f"Request error for endpoint {endpoint}: {e}")
            raise Exception(f"API request failed: {str(e)}")
        
    @classmethod
    def _get_lustr_compatibility_data(cls, data, target_match_id, *, timed):
        if not isinstance(data, dict) or data.get('success') is False:
            return None

        user_matches = (data.get('result') or {}).get('user_matches') or []
        match = next((match for match in user_matches if match.get('id') == target_match_id), None)
        if match is None:
            logger.warning("No Lustr result found for match %s", target_match_id)
            return None

        result = match.get('result') or {}
        summary_key = 'summaryTime' if timed else 'summaryNoTime'
        summary = result.get(summary_key)
        if not isinstance(summary, dict) or summary.get('total_relationship') is None:
            logger.warning("No usable %s found for match %s", summary_key, target_match_id)
            return None

        api_response = normalize_lustr_result(result, summary, timed=timed)
        return {
            'overall_score': api_response['scores']['total_relationship'],
            **lustr_parameter_scores(api_response),
            'description': '' if timed else (
                'Some fields are unavailable because a birth time is missing.'
            ),
            'api_response': api_response,
        }
    
    @classmethod
    def _call_api(cls, birth1, birth2):
        """Request Lustr compatibility for one pair."""
        try:
            data = {'user': birth1, 'matches': [birth2]}
            response = cls.make_request('lustr-compatibility/', data)

            if response and response.ok:
                return response.json()
            else:
                logger.error(f"API call failed with status: {response.status_code if response else 'No response'}")
                return None
                
        except Exception as e:
            logger.error(f"Error in Dilaanu API Call: {e}")

    # @classmethod
    # def _call_api(cls, birth1, birth2):
    #     """
    #     -------------------------------------------------------
    #     MOCK IMPLEMENTATION — replace with real API call later
    #     Returns random compatibility scores between 1 and 10.
    #     -------------------------------------------------------
    #     """
    #     logger.info("Using mock astrology API — returning random scores")

    #     def rand():
    #         return round(random.uniform(1, 10), 1)

    #     overall = round(
    #         (rand() + rand() + rand() + rand()) / 4, 1
    #     )

    #     return {
    #         "overall_score":     overall,
    #         "compatibility":       rand(),
    #         "durability":      rand(),
    #         "chemistry":     rand(),
    #         "sizzle":      rand(),
    #         "destiny":   rand(),
    #         "friendship":    rand(),
    #         "waity":   rand(),
    #         "description": (
    #             f"This is a mock compatibility result. "
    #             f"Overall score: {overall}/10. "
    #             f"Replace AstrologyService._call_api() with your real API when ready."
    #         ),
    #     }


    # @classmethod
    # def _validate_response(cls, data):
    #     if not isinstance(data, dict):
    #         raise Exception("Invalid API response format")

    #     if 'overall_score' not in data:
    #         raise Exception("Incomplete API response")


    # @classmethod
    # def _parse(cls, r):
    #     return {
    #         'overall_score':     r.get('overall_score', 0),
    #         'compatibility':       r.get('compatibility'),
    #         'durability':      r.get('durability'),
    #         'chemistry':     r.get('chemistry'),
    #         'sizzle':      r.get('sizzle'),
    #         'destiny':   r.get('destiny'),
    #         'friendship':    r.get('friendship'),
    #         'waity':   r.get('waity'),
    #         'description':             r.get('description', ''),
    #         'api_response':            r,
    #     }
