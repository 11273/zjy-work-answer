# -*- coding: utf-8 -*-
# @Time : 2022/3/31 9:54
# @Author : Melon
# @Site : 
# @File : look_video.py
# @Software: PyCharm
import base64
import json
import logging
import random
import time
from datetime import timedelta, datetime
from urllib.parse import quote

from Crypto.Cipher import AES
from Crypto.Hash import MD5
from Crypto.Util.Padding import pad
from ZJYMain.audio_utils import time_to_seconds
from ZJYMain.resources import ResourceUnavailable, file_metadata, metadata_duration, metadata_pages

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
)
logger = logging.getLogger(__name__)

headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/87.0.4280.88 Safari/537.36',
}

BASE_URL = 'https://zjy2.icve.com.cn/prod-api'

# 获取学习课程列表
GET_LEARNNING_COURSE_LIST = BASE_URL + '/spoc/courseInfoStudent/myCourseList'

# 获取内容资源列表 fast
GET_STUDENT_TEACH_DATE_FAST = BASE_URL + '/spoc/courseFaceTeachActivity/getStudentTeachDate'

# 获取一级目录
GET_PROCESS_LIST = BASE_URL + '/spoc/courseDesign/study/record'
GET_PROCESS_LIST_FAST = BASE_URL + '/spoc/courseFaceTeachInfo/fast/student/info'

# 刷课记录时长
# 旧接口 /spoc/studyRecord/update 已停用，固定返回“版本已升级”提示。
# 新接口：POST /spoc/studyRecord，请求体仍为 {"param": "<AES加密后的JSON>"}
STU_PROCESS_CELL_LOG = BASE_URL + '/spoc/studyRecord'
STU_PROCESS_CELL_LOG_FAST = BASE_URL + '/spoc/fast/course/study'

# PPT类型获取总页数
GET_URL_PNGS = BASE_URL + '/spoc/oss/getUrlPngs'

# 视频获取时长（旧接口 upload.icve.com.cn/{url}/status 已 502 停用）
# 新接口：POST https://urc.icve.com.cn/stage-api/{url}/status?productId=...
GET_VIDEO_TIME = 'https://urc.icve.com.cn/stage-api/{}/status?productId=86f10208b7aa4d04b36c9600827a8272'

is_fast = False


# 1.获取所有课程
def get_learnning_course_list(session):
    data = {
        'pageNum': 1,
        'pageSize': 1000
    }
    result = session.get(url=GET_LEARNNING_COURSE_LIST, headers=headers, params=data)
    return result.json()


# 2.得到资源列表 fast
def get_process_list_fast(session, course_id, course_info_id, open_class_id):
    # 获取结束时间（今天+1天）
    end_date = datetime.now() + timedelta(days=1)
    # 获取开始时间（结束时间-365天）
    start_date = end_date - timedelta(days=365)
    data = {
        "courseId": course_id,
        "courseInfoId": course_info_id,
        "classId": open_class_id,
        "startDate": start_date.strftime("%Y-%m-%d"),
        "endDate": end_date.strftime("%Y-%m-%d"),
        "pageNum": 1,
        "pageSize": 1000,
        "teachType": 1
    }

    result = session.get(url=GET_STUDENT_TEACH_DATE_FAST, params=data, headers=headers)
    return result.json()


# 2.得到一级目录
def get_process_list(session, course_id, course_info_id, open_class_id, parent_id, level, start_date=''):
    if is_fast:
        data = {
            "courseId": course_id,
            "courseInfoId": course_info_id,
            "classId": open_class_id,
            "teachType": "1",
            "startDate": start_date,
            "EndDate": start_date,
            "requireType": "2"
        }

        result = session.get(url=GET_PROCESS_LIST_FAST, params=data, headers=headers)
    else:
        data = {
            'courseId': course_id,
            'courseInfoId': course_info_id,
            'parentId': parent_id,
            "level": level,
            "classId": open_class_id
        }

        result = session.get(url=GET_PROCESS_LIST, params=data, headers=headers)
    return result.json()


# 6.开始刷课--------->
def stu_process_cell_log(session, course_info_id, class_id, study_time, source_id, total_num):
    """
    提交学习记录（刷课进度）。

    :param session: 已登录的 requests.Session
    :param course_info_id: 课程信息 ID
    :param class_id: 班级 ID
    :param study_time: 本次学习时长（秒）
    :param source_id: 资源 ID
    :param total_num: 资源总页数 / 总时长
    :return: 服务端返回的提示信息，失败时返回 None
    """
    valid_total = isinstance(total_num, int) and not isinstance(total_num, bool) and total_num > 0
    if not course_info_id or not class_id or not source_id or not valid_total:
        logging.error("提交参数缺少课程、班级、资源 ID 或有效资源总量")
        return None
    data = {
        "courseInfoId": course_info_id,
        "classId": class_id,
        "studyTime": study_time,
        "sourceId": source_id,
        "totalNum": total_num,
        "actualNum": total_num,
        "lastNum": total_num,
    }
    if is_fast:
        data['type'] = 1

    def encrypt_data(_data):
        access_token = session.access_token
        key = MD5.new(access_token.encode()).hexdigest()[:16]
        data_bytes = json.dumps(_data, separators=(',', ':')).encode('utf-8')
        padded_data = pad(data_bytes, AES.block_size)
        cipher = AES.new(key.encode('utf-8'), AES.MODE_ECB)
        encrypted_data = cipher.encrypt(padded_data)
        return base64.b64encode(encrypted_data).decode()

    param = {"param": quote(encrypt_data(data))}
    urls = [STU_PROCESS_CELL_LOG_FAST, STU_PROCESS_CELL_LOG] if is_fast else [STU_PROCESS_CELL_LOG]
    for index, url in enumerate(urls):
        try:
            result = session.post(url=url, json=param, headers=headers, timeout=(10, 30))
            result.raise_for_status()
            resp = result.json()
            if isinstance(resp, dict) and resp.get('code') in (200, '200'):
                return resp.get('msg') or '操作成功'
            reason = (resp.get('msg') or '业务请求失败') if isinstance(resp, dict) else '响应格式错误'
        except Exception as error:
            # 异常文本或完整响应可能包含凭据，只记录异常类型。
            reason = type(error).__name__
        if index + 1 < len(urls):
            logging.warning("快速课程接口提交失败(%s)，尝试标准接口", reason)
        else:
            logging.error("提交学习记录失败: %s", reason)
    return None


# 获取总页数
def get_url_pngs(session, file_url):
    """
    获取课件（pdf/ppt/doc）转换后的总页数。

    文件未转换完成或接口异常时返回 0 表示未知，由调用方提示并跳过。
    """
    data = {'fileUrl': file_url}
    try:
        result = session.get(url=GET_URL_PNGS, params=data, headers=headers, timeout=30)
        result.raise_for_status()
        resp = result.json()
    except Exception as e:
        logging.warning("获取课件页数失败: %s", type(e).__name__)
        return 0

    if not isinstance(resp, dict) or resp.get('code') not in (200, '200') or not isinstance(resp.get('data'), list):
        logging.warning("获取课件页数失败：响应未包含有效的页面列表")
        return 0

    return len(resp['data'])


# 获取总时长
def get_video_time(session, file_url):
    """
    调用官方转码服务获取视频信息（含时长）。

    接口：POST https://urc.icve.com.cn/stage-api/{url}/status?productId=...
    失败时返回 None，由调用方降级处理，避免 .json() 抛出 JSONDecodeError。
    """
    if not file_url:
        return None

    try:
        result = session.post(url=GET_VIDEO_TIME.format(file_url), headers=headers, timeout=20)
        result.raise_for_status()
        payload = result.json()
        if not isinstance(payload, dict) or payload.get('code') not in (None, 200, '200'):
            logging.warning("获取媒体信息失败：响应格式错误或业务请求失败")
            return None
        return payload
    except Exception as e:
        logging.warning("获取媒体信息失败: %s", type(e).__name__)
        return None


def get_media_duration_seconds(session, info):
    """读取平台元数据或转码服务中的真实时长；未知时返回 None。"""
    seconds = metadata_duration(info)
    if seconds:
        return seconds
    metadata = file_metadata(info)
    payload = get_video_time(session, metadata.get('url') or info.get('urlShort'))
    args = payload.get('args') if isinstance(payload, dict) else None
    if isinstance(args, dict):
        seconds = time_to_seconds(args.get('duration'))
        if seconds > 0:
            return seconds
    return None


def get_video_duration_seconds(session, info):
    """兼容现有调用方，视频时长未知时返回 None。"""
    return get_media_duration_seconds(session, info)


def study_record(session, info, class_id):
    """
    根据资源类型提交单条学习记录。

    :param session: 已登录的 requests.Session
    :param info: 资源信息（课程目录叶子节点）
    :param class_id: 班级 ID
    :return: True 表示请求成功，False 表示失败，None 表示未提交
    """
    name = info.get('name') or info.get('title')
    file_type = str(info.get('fileType') or '').strip().lower()
    course_id = info.get('id') or info.get('activityId')
    course_info_id = info.get('courseInfoId')
    if not course_id or not course_info_id or not class_id:
        logging.error("资源缺少课程、班级或资源 ID：%s", name)
        return False
    try:
        if file_type in {'img', '图文', 'png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp'}:
            total_num = 1
            study_time = random.randint(12, 22)
        elif file_type in {'pdf', 'ppt', 'pptx', 'doc', 'docx', 'xls', 'xlsx'}:
            total_num = metadata_pages(info)
            if total_num is None:
                url = file_metadata(info).get('url')
                total_num = get_url_pngs(session, url) if url else 0
            if not total_num:
                raise ResourceUnavailable('页数未知或课件尚未转换完成')
            study_time = random.randint(12, 22)
        elif file_type in {'video', 'mp4', 'avi', 'mov', 'wmv', 'mpg', 'mpeg', 'flv',
                           'm4v', 'mkv', 'webm', 'audio', 'mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg', 'wma'}:
            total_num = get_media_duration_seconds(session, info)
            if total_num is None:
                raise ResourceUnavailable('平台未提供有效的音视频时长')
            study_time = total_num + random.randint(12, 22)
        else:
            logging.info("跳过不支持的资源类型 %s：%s", file_type, name)
            return None
    except ResourceUnavailable as error:
        logging.warning("跳过 %s：%s，本次不提交进度，待元数据就绪后重试", name, error)
        return None

    time.sleep(random.randint(5, 10))
    message = stu_process_cell_log(session, course_info_id, class_id, study_time, course_id, total_num)
    if message is None:
        logging.error("资源进度提交失败：%s", name)
        return False
    logging.info("进度请求成功：%s | 资源总量 %s | 响应 %s；学习时长以平台记录为准", name, total_num, message)
    time.sleep(random.randint(5, 10))
    return True


def _study_stats():
    return {'submitted': 0, 'skipped': 0, 'failed': 0}


def _process_resource(session, info, class_id, stats):
    try:
        result = study_record(session, info, class_id)
    except Exception as error:
        logging.error("处理资源失败: %s", type(error).__name__)
        stats['failed'] += 1
        return
    if result is True:
        stats['submitted'] += 1
    elif result is None:
        stats['skipped'] += 1
    else:
        stats['failed'] += 1


def process_standard_course(session, i, stats=None):
    """处理标准课程"""
    stats = stats if stats is not None else _study_stats()
    # 一级目录
    moduleList1 = get_process_list(session, i['courseId'], i['courseInfoId'], i['classId'], 0, 1)

    for j in moduleList1:
        if j['speed'] == 100:
            logging.info("\t%s 课程已刷进度 100", j['name'])
            continue
        logging.info("\t%s", j['name'])
        # 二级目录
        time.sleep(random.uniform(0.5, 1))
        moduleList2 = get_process_list(session, i['courseId'], i['courseInfoId'], i['classId'], j['id'], 2)
        for k in moduleList2:
            # time.sleep(random.uniform(0.5, 1))
            logging.info("\t\t%s", k['name'])
            # 三级目录
            moduleList3 = get_process_list(session, i['courseId'], i['courseInfoId'], i['classId'], k['id'], 3)
            for m in moduleList3:
                # time.sleep(random.uniform(0.5, 1))
                if m['speed'] == 100:
                    logging.info("\t\t\t%s 课程已刷进度 100", m['name'])
                    continue
                logging.info("\t\t\t\t%s", m['name'])
                # 如果只有三级目录
                if not m.get('children') or not len(m.get('children', [])):
                    # 如果课程完成-不刷课
                    if m['speed'] == 100:
                        logging.info("\t\t\t\t\t%s 课程已刷进度 100%", m['name'])
                        continue
                    # 将信息拿去刷课
                    _process_resource(session, m, i['classId'], stats)
                # 四级目录(最终)
                else:
                    for n in m.get('children', []):
                        # time.sleep(random.uniform(1, 1.5))
                        # 如果课程完成-不刷课
                        if n['speed'] == 100:
                            logging.info("\t\t\t\t\t%s 课程已刷进度 100", n['name'])
                            continue
                        # 将信息拿去刷课

                        _process_resource(session, n, i['classId'], stats)
    return stats


def process_fast_course(session, i, stats=None):
    """处理快速课程"""
    stats = stats if stats is not None else _study_stats()
    moduleList1 = get_process_list_fast(session, i['courseId'], i['courseInfoId'], i['classId'])
    for k in moduleList1.get('rows', []):
        # time.sleep(random.uniform(0.5, 1))
        logging.info("\t\t%s %s 活动: %s", k['dateStr'], k['name'], k['num'])
        # 进入级目录
        moduleList2 = get_process_list(session, i['courseId'], i['courseInfoId'], i['classId'], k.get('id'), 3,
                                       k['dateStr'])
        for m in moduleList2.get('data', []):
            # time.sleep(random.uniform(0.5, 1))
            if m['speed'] == 100:
                logging.info("\t\t\t%s 课程已刷进度 100", m['title'])
                continue
            logging.info("\t\t\t\t%s", m['title'])
            # 如果课程完成-不刷课
            if m['speed'] == 100:
                logging.info("\t\t\t\t\t%s 课程已刷进度 100%", m['title'])
                continue
            # 将信息拿去刷课
            _process_resource(session, m, i['classId'], stats)
    return stats


def start(session, jump_content):
    global is_fast
    stats = _study_stats()
    separator = "*" * 40
    logger.info(separator)
    logger.info(f"运行信息")
    logger.info(separator)
    logger.info(f"* 跳过课程: {jump_content if jump_content is not None else ''}")
    logger.info(separator)
    logger.info("开始执行")
    logger.info(separator)
    course = get_learnning_course_list(session)

    jump_list = []
    if jump_content is not None and '#' in jump_content:
        jump_list = jump_content.split('#')[1:]

    logging.info("--------------------------------【加载课程】---------------------------")
    for i in course['rows']:
        logging.info("【%s%%】《%s》- %s %s", i['studySpeed'], i['courseName'], i['presidingTeacher'], i['termName'])
    logging.info("--------------------------------【加载完成】---------------------------")
    time.sleep(random.uniform(1, 1.5))
    for i in course['rows']:
        if i['studySpeed'] == 100:
            logging.info("进入课程：【%s】课程已刷进度 100 - 跳过", i['courseName'])
            continue
        else:
            logging.info("进入课程：【%s】", i['courseName'])

        if any(s in i['courseName'] for s in jump_list):
            logger.info("\t匹配到过滤条件: %s - 跳过", i['courseName'])
            continue
        time.sleep(random.uniform(1, 1.5))
        if i['isCriteria'] == 0:
            # 快速课程
            is_fast = True
            process_fast_course(session, i, stats)
        else:
            # 标准课程
            is_fast = False
            process_standard_course(session, i, stats)
    logger.info("本次进度处理结束：请求成功 %s，未提交 %s，失败 %s", stats['submitted'], stats['skipped'], stats['failed'])
    if stats['skipped'] or stats['failed']:
        logger.warning("仍有资源未提交成功，请按上方提示检查元数据或接口错误后重试。")
    logger.info("进度请求成功不代表学习时长达标，学习时长以平台记录和课程要求为准。")
    return stats
