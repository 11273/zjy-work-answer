"""读取平台提供的资源元数据，未知值不能作为完成量提交。"""
import json
import math

from ZJYMain.audio_utils import time_to_seconds


class ResourceUnavailable(ValueError):
    """资源缺少可信的页数或时长，等待元数据就绪后重试。"""


def file_metadata(info):
    raw = info.get('fileUrl')
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    if raw.startswith(('https://', 'http://')):
        return {'url': raw}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def metadata_duration(info):
    for data in (info, file_metadata(info)):
        for key in ('duration', 'videoTime', 'audioTime'):
            seconds = time_to_seconds(data.get(key))
            if seconds > 0:
                return seconds
    return None


def metadata_pages(info):
    for data in (info, file_metadata(info)):
        for key in ('page_count', 'pageCount'):
            value = data.get(key)
            if isinstance(value, bool):
                continue
            try:
                number = float(value)
                if math.isfinite(number) and number > 0 and number.is_integer():
                    return int(number)
            except (TypeError, ValueError, OverflowError):
                continue
    return None
