import base64
import json
import unittest
from urllib.parse import unquote
from unittest.mock import MagicMock, Mock, patch

import requests
from Crypto.Cipher import AES
from Crypto.Hash import MD5
from Crypto.Util.Padding import unpad

from ZJYMain import look_video
from ZJYMain.audio_utils import time_to_seconds
from ZJYMain.resources import file_metadata, metadata_pages


def response(payload, status=200):
    result = Mock(status_code=status)
    result.json.return_value = payload
    if status >= 400:
        result.raise_for_status.side_effect = requests.HTTPError(response=result)
    return result


class StudyTests(unittest.TestCase):
    def setUp(self):
        look_video.is_fast = False
        self.session = Mock(access_token='offline-test-token')
        self.session.post.return_value = response({'code': 200, 'msg': '操作成功'})
        sleeper = patch.object(look_video.time, 'sleep')
        self.sleep = sleeper.start()
        self.addCleanup(sleeper.stop)
        network = patch('requests.sessions.Session.request', side_effect=AssertionError('Unexpected real network request'))
        network.start()
        self.addCleanup(network.stop)

    def resource(self, kind, **extra):
        item = {'id': 'resource', 'courseInfoId': 'course', 'fileType': kind, 'name': '离线课件',
                'fileUrl': json.dumps({'url': 'media-id', 'size': 10 * 1024 * 1024})}
        item.update(extra)
        return item

    def payload(self, call=None):
        call = call or self.session.post.call_args
        key = MD5.new(self.session.access_token.encode()).hexdigest()[:16].encode()
        encrypted = base64.b64decode(unquote(call.kwargs['json']['param']))
        return json.loads(unpad(AES.new(key, AES.MODE_ECB).decrypt(encrypted), AES.block_size))

    def test_official_fractional_media_duration_is_used(self):
        self.session.post.side_effect = [response({'args': {'duration': '00:11:52.542'}}), response({'code': 200})]
        self.assertTrue(look_video.study_record(self.session, self.resource('video'), 'class'))
        payload = self.payload()
        self.assertEqual((payload['actualNum'], payload['lastNum'], payload['totalNum']), (712.542, 712.542, 712.542))
        self.assertEqual(payload['classId'], 'class')
        self.assertIsInstance(payload['studyTime'], int)
        self.assertEqual(self.session.post.call_args.kwargs['url'], look_video.STU_PROCESS_CELL_LOG)

    def test_unknown_media_duration_never_submits_estimated_or_default_values(self):
        for kind in ('video', 'mp4', 'audio', 'mp3'):
            with self.subTest(kind=kind):
                self.session.reset_mock()
                self.session.post.return_value = response({'args': None})
                self.assertIsNone(look_video.study_record(self.session, self.resource(kind), 'class'))
                self.assertEqual(self.session.post.call_count, 1)
                self.assertIn('/stage-api/', self.session.post.call_args.kwargs['url'])
        self.sleep.assert_not_called()

    def test_media_without_file_url_or_size_is_skipped_without_post(self):
        self.assertIsNone(look_video.study_record(self.session, self.resource('video', fileUrl=None), 'class'))
        self.session.post.assert_not_called()

    def test_invalid_official_durations_never_trigger_a_completion_post(self):
        for value in (None, '', '0', '00:00:00', 'NaN', 'inf', '-5', 'bad value'):
            with self.subTest(duration=value):
                self.session.reset_mock()
                self.session.post.return_value = response({'args': {'duration': value}})
                self.assertIsNone(look_video.study_record(self.session, self.resource('video'), 'class'))
                self.assertEqual(self.session.post.call_count, 1)

    def test_invalid_media_response_shapes_are_skipped(self):
        for value in (None, [], 'bad', {'args': []}, {'code': 500, 'args': {'duration': '60'}}):
            with self.subTest(payload=value):
                self.session.reset_mock()
                self.session.post.return_value = response(value)
                self.assertIsNone(look_video.study_record(self.session, self.resource('video'), 'class'))
                self.assertEqual(self.session.post.call_count, 1)

    def test_media_http_error_does_not_use_error_body_duration(self):
        self.session.post.return_value = response({'args': {'duration': '600'}}, status=503)
        self.assertIsNone(look_video.study_record(self.session, self.resource('video'), 'class'))
        self.assertEqual(self.session.post.call_count, 1)

    def test_metadata_duration_can_be_used_without_transcoder(self):
        for kind, extra in [('video', {'videoTime': '00:02:03.5'}),
                            ('audio', {'fileUrl': {'duration': 123, 'url': 'media-id'}}),
                            ('mp3', {'audioTime': 123})]:
            with self.subTest(kind=kind):
                self.session.reset_mock()
                self.assertTrue(look_video.study_record(self.session, self.resource(kind, **extra), 'class'))
                self.assertEqual(self.payload()['totalNum'], 123.5 if extra.get('videoTime') else 123)
                self.assertEqual(self.session.post.call_count, 1)

    def test_conversion_pending_or_failed_document_never_submits_one_page(self):
        for payload in ({'code': 200, 'data': None}, {'code': 500, 'msg': '转换失败'}, {'code': 200, 'data': []}):
            with self.subTest(payload=payload):
                self.session.get.return_value = response(payload)
                self.assertIsNone(look_video.study_record(self.session, self.resource('pptx'), 'class'))
        self.session.post.assert_not_called()

    def test_document_request_failure_is_skipped(self):
        self.session.get.side_effect = requests.Timeout('offline timeout')
        self.assertIsNone(look_video.study_record(self.session, self.resource('pdf'), 'class'))
        self.session.post.assert_not_called()

    def test_document_response_requires_an_actual_page_list(self):
        for data in ('page.png', {'url': 'page.png'}, 1):
            with self.subTest(data=data):
                self.session.get.return_value = response({'code': 200, 'data': data})
                self.assertIsNone(look_video.study_record(self.session, self.resource('docx'), 'class'))
        self.session.post.assert_not_called()

    def test_document_page_count_is_preserved(self):
        self.session.get.return_value = response({'code': '200', 'data': ['1.png', '2.png', '3.png']})
        self.assertTrue(look_video.study_record(self.session, self.resource('pptx'), 'class'))
        self.assertEqual(self.payload()['totalNum'], 3)

    def test_known_single_page_document_is_allowed(self):
        self.session.get.return_value = response({'code': 200, 'data': ['1.png']})
        self.assertTrue(look_video.study_record(self.session, self.resource('pdf'), 'class'))
        self.assertEqual(self.payload()['totalNum'], 1)

    def test_document_metadata_pages_are_validated_and_used(self):
        for extra in ({'pageCount': '8'}, {'fileUrl': {'page_count': 8}}):
            with self.subTest(extra=extra):
                self.session.reset_mock()
                self.assertTrue(look_video.study_record(self.session, self.resource('docx', **extra), 'class'))
                self.assertEqual(self.payload()['totalNum'], 8)
                self.session.get.assert_not_called()

    def test_image_does_not_need_media_metadata(self):
        self.assertTrue(look_video.study_record(self.session, self.resource('img', fileUrl='invalid JSON'), 'class'))
        self.assertEqual(self.payload()['totalNum'], 1)

    def test_read_only_check_validates_metadata_without_progress_posts_or_sleep(self):
        self.assertTrue(look_video.study_record(self.session, self.resource('video', videoTime=111.64), 'class', dry_run=True))
        self.session.post.assert_not_called()
        self.sleep.assert_not_called()

    def test_zero_duration_audio_is_parsed_from_actual_mp3_without_login_headers(self):
        audio = self.resource('audio', fileUrl={'duration': 0, 'url': 'ssykt/g@sample.mp3',
                              'ossGenUrl': 'https://file.icve.com.cn/ssykt_gen/sample.mp3'})
        self.session.post.return_value = response({'args': {'duration': '00:00:00'}})
        download = MagicMock()
        download.__enter__.return_value = download
        download.headers = {}
        # 100 MPEG-1 Layer III frames, 128 kbit/s, 44100 Hz.
        download.iter_content.return_value = [bytes.fromhex('fffb9000') + bytes(413)] * 100
        with patch.object(look_video.requests, 'get', return_value=download) as get:
            seconds = look_video.get_media_duration_seconds(self.session, audio)
        self.assertAlmostEqual(seconds, 2.61, delta=0.03)
        self.assertEqual(get.call_args.args, ('https://file.icve.com.cn/ssykt_gen/sample.mp3/file.mp3',))
        self.assertNotIn('Authorization', get.call_args.kwargs['headers'])
        download.__exit__.assert_called_once()

    def test_invalid_or_oversized_mp3_remains_unknown(self):
        for content, size in [(b'<html>error</html>', '18'), (b'', str(51 * 1024 * 1024))]:
            download = MagicMock()
            download.__enter__.return_value = download
            download.headers = {'Content-Length': size}
            download.iter_content.return_value = [content]
            with patch.object(look_video.requests, 'get', return_value=download):
                self.assertIsNone(look_video.get_mp3_file_duration('https://example.invalid/audio.mp3'))
            download.__exit__.assert_called_once()

    def test_official_wma_metadata_uses_converted_mp3_as_the_browser_does(self):
        info = self.resource('audio', fileUrl={'duration': 0, 'url': 'doc/g@legacy.wma',
                             'ossGenUrl': 'https://file.icve.com.cn/file_gen_doc/legacy.wma'})
        self.session.post.return_value = response({'args': {'duration': '00:00:00', 'type': 'wma'}})
        with patch.object(look_video, 'get_mp3_file_duration', return_value=66.71673469387756) as parse:
            self.assertAlmostEqual(look_video.get_media_duration_seconds(self.session, info), 66.716735, places=5)
        parse.assert_called_once_with('https://file.icve.com.cn/file_gen_doc/legacy.wma/file.mp3')

    def test_readonly_course_flow_visits_completed_resources_without_saving(self):
        course = {'courseId': 'course', 'courseInfoId': 'info', 'classId': 'class', 'isCriteria': 1,
                  'courseName': '课程', 'studySpeed': 100, 'presidingTeacher': '教师', 'termName': '学期'}
        data = [[{'id': 'chapter', 'name': '章', 'speed': 100}],
                [{'id': 'section', 'name': '节'}], [self.resource('video', videoTime=111.64, speed=100)]]
        with patch.object(look_video, 'get_learnning_course_list', return_value={'rows': [course]}), \
             patch.object(look_video, 'get_process_list', side_effect=data):
            stats = look_video.start(self.session, None, dry_run=True)
        self.assertEqual(stats, {'submitted': 0, 'skipped': 0, 'failed': 0, 'checked': 1})
        self.session.post.assert_not_called()

    def test_assessments_and_discussions_are_not_submitted(self):
        for kind in ('作业', '测验', '考试', '讨论'):
            self.assertIsNone(look_video.study_record(self.session, self.resource(kind), 'class'))
        self.session.post.assert_not_called()

    def test_missing_identifiers_do_not_produce_a_post(self):
        for extra in ({'id': None}, {'courseInfoId': None}):
            self.assertFalse(look_video.study_record(self.session, self.resource('img', **extra), 'class'))
        self.session.post.assert_not_called()

    def test_failed_save_is_not_reported_as_a_success(self):
        self.session.post.return_value = response({'code': 500, 'msg': '保存失败'})
        with self.assertLogs(level='ERROR') as captured:
            self.assertFalse(look_video.study_record(self.session, self.resource('img'), 'class'))
        self.assertIn('资源进度提交失败', '\n'.join(captured.output))

    def test_compatibility_video_helper_returns_unknown_without_estimation(self):
        self.session.post.return_value = response({'args': None})
        self.assertIsNone(look_video.get_video_duration_seconds(self.session, self.resource('video')))

    def test_standard_business_failure_returns_none(self):
        self.session.post.return_value = response({'code': 500, 'msg': '保存失败'})
        self.assertIsNone(look_video.stu_process_cell_log(self.session, 'course', 'class', 60, 'resource', 60))
        self.assertEqual(self.session.post.call_count, 1)

    def test_invalid_totals_are_rejected_at_the_submission_boundary(self):
        for total in (None, 0, -1, True, '30', float('nan'), float('inf')):
            self.assertIsNone(look_video.stu_process_cell_log(self.session, 'course', 'class', 60, 'resource', total))
        self.session.post.assert_not_called()

    def test_fast_failures_never_use_incompatible_standard_resource_endpoint(self):
        for failure in (requests.ConnectionError('offline'), requests.Timeout('offline'),
                        response({'code': 500, 'msg': '不可用'}), response(None), response({'code': 200}, status=502)):
            with self.subTest(failure=type(failure).__name__):
                look_video.is_fast = True
                self.session.reset_mock()
                self.session.post.side_effect = [failure]
                self.assertIsNone(look_video.stu_process_cell_log(self.session, 'course', 'class', 60, 'resource', 60))
                self.assertEqual(self.session.post.call_count, 1)
                call = self.session.post.call_args
                self.assertEqual(call.kwargs['url'], look_video.STU_PROCESS_CELL_LOG_FAST)
                self.assertEqual(self.payload()['type'], 1)

    def test_fast_html_response_is_a_failure_without_another_submission(self):
        look_video.is_fast = True
        failed = response(None)
        failed.json.side_effect = ValueError('HTML instead of JSON')
        self.session.post.return_value = failed
        self.assertIsNone(look_video.stu_process_cell_log(self.session, 'course', 'class', 60, 'resource', 60))
        self.assertEqual(self.session.post.call_count, 1)

    def test_fast_success_does_not_duplicate_the_submission(self):
        look_video.is_fast = True
        self.assertEqual(look_video.stu_process_cell_log(self.session, 'course', 'class', 60, 'resource', 60), '操作成功')
        self.assertEqual(self.session.post.call_count, 1)

    def test_invalid_study_time_is_rejected_without_network_requests(self):
        for seconds in (0, -1, None, True, float('inf'), float('nan')):
            self.assertIsNone(look_video.stu_process_cell_log(self.session, 'course', 'class', seconds, 'resource', 60))
        self.session.post.assert_not_called()

    def test_request_exception_does_not_expose_credentials(self):
        self.session.post.side_effect = requests.ConnectionError('https://example.invalid/?token=PRIVATE_TEST_TOKEN')
        with self.assertLogs(level='ERROR') as captured:
            look_video.stu_process_cell_log(self.session, 'course', 'class', 60, 'resource', 60)
        self.assertNotIn('PRIVATE_TEST_TOKEN', '\n'.join(captured.output))

    def test_processing_continues_and_counts_failed_skipped_and_submitted(self):
        stats = look_video._study_stats()
        with patch.object(look_video, 'study_record', side_effect=[None, RuntimeError('invalid data'), False, True]):
            for _ in range(4):
                look_video._process_resource(self.session, self.resource('img'), 'class', stats)
        self.assertEqual(stats, {'submitted': 1, 'skipped': 1, 'failed': 2})

    def test_standard_and_fast_course_flow_share_accurate_counts(self):
        standard = {'courseId': 'standard', 'courseInfoId': 'course', 'classId': 'class',
                    'studySpeed': 0, 'courseName': '标准课程', 'presidingTeacher': '教师', 'termName': '学期', 'isCriteria': 1}
        fast = dict(standard, courseId='fast', courseName='快速课程', isCriteria=0)
        leaves = [self.resource('img', id='image'), self.resource('ppt', id='pending'),
                  self.resource('video', id='unknown'), self.resource('img', id='save-failed')]
        for leaf in leaves:
            leaf['speed'] = 0

        def course_content(session, course_id, course_info_id, class_id, parent, level, start_date=''):
            if course_id == 'fast':
                return {'data': [self.resource('audio', id='audio', title='音频', speed=0, duration=60)]}
            return {1: [{'id': 'chapter', 'name': '章', 'speed': 0}],
                    2: [{'id': 'section', 'name': '节'}], 3: leaves}[level]

        submitted = []
        def post(**kwargs):
            if '/stage-api/' in kwargs['url']:
                return response({'args': None})
            key = MD5.new(self.session.access_token.encode()).hexdigest()[:16].encode()
            encrypted = base64.b64decode(unquote(kwargs['json']['param']))
            payload = json.loads(unpad(AES.new(key, AES.MODE_ECB).decrypt(encrypted), AES.block_size))
            submitted.append(payload['sourceId'])
            return response({'code': 500 if payload['sourceId'] == 'save-failed' else 200, 'msg': '响应'})

        self.session.get.return_value = response({'code': 200, 'data': None})
        self.session.post.side_effect = post
        with patch.object(look_video, 'get_learnning_course_list', return_value={'rows': [standard, fast]}), \
             patch.object(look_video, 'get_process_list', side_effect=course_content), \
             patch.object(look_video, 'get_process_list_fast', return_value={'rows': [
                 {'id': 'activity', 'dateStr': '2026-12-02', 'name': '活动', 'num': 1}]}):
            result = look_video.start(self.session, jump_content=None)
        self.assertEqual(result, {'submitted': 2, 'skipped': 2, 'failed': 1})
        self.assertEqual(submitted, ['image', 'save-failed', 'audio'])


class MetadataTests(unittest.TestCase):
    def test_duration_formats(self):
        for value, expected in [('00:11:52.542', 712.542), ('02:03.5', 123.5), ('123.5', 123.5), (123, 123)]:
            self.assertEqual(time_to_seconds(value), expected)

    def test_invalid_durations_are_zero_and_do_not_raise(self):
        for value in (None, '', -1, '01:-02:03', 'NaN', 'inf', '1e309', '1:2:3:4', True):
            with self.subTest(value=value):
                self.assertEqual(time_to_seconds(value), 0)


class CourseListTests(unittest.TestCase):
    def test_current_official_list_reads_all_pages_including_migrated_courses(self):
        session = Mock()
        session.get.side_effect = [response({'code': 200, 'rows': [{'id': 'current'}], 'total': 2}),
                                   response({'code': 200, 'rows': [{'id': 'migrated'}], 'total': 2})]
        result = look_video.get_learnning_course_list(session)
        self.assertEqual([r['id'] for r in result['rows']], ['current', 'migrated'])
        self.assertTrue(session.get.call_args.kwargs['url'].endswith('/myCourseListNew'))
        self.assertEqual(session.get.call_args.kwargs['params']['pageNum'], 2)

    def test_repeated_pages_and_business_failure_are_errors(self):
        for payload in ({'code': 401}, {'code': 200, 'rows': [{'id': 'same'}], 'total': 2}):
            session = Mock()
            session.get.return_value = response(payload)
            with self.assertRaises(RuntimeError):
                look_video.get_learnning_course_list(session)

    def test_historical_fast_activities_are_queried_from_course_start(self):
        session = Mock()
        session.get.return_value = response({'code': 200, 'rows': [
            {'dateStr': '2025-05-14', 'num': 19}], 'total': 1})
        result = look_video.get_process_list_fast(session, 'course', 'info', 'class', '2025-05-14 20:44:16')
        self.assertEqual(result['rows'][0]['num'], 19)
        self.assertEqual(session.get.call_args.kwargs['params']['startDate'], '2025-05-14')

    def test_missing_start_date_does_not_limit_query_to_last_year(self):
        session = Mock()
        session.get.return_value = response({'code': 200, 'rows': [], 'total': 0})
        look_video.get_process_list_fast(session, 'course', 'info', 'class')
        self.assertEqual(session.get.call_args.kwargs['params']['startDate'], '1970-01-01')

    def test_file_metadata_accepts_dict_json_and_direct_url(self):
        for value in ({'url': 'media'}, '{"url":"media"}'):
            self.assertEqual(file_metadata({'fileUrl': value})['url'], 'media')
        self.assertEqual(file_metadata({'fileUrl': 'https://example.invalid/file.pdf'})['url'], 'https://example.invalid/file.pdf')
        for value in (None, '', 'invalid', '[1]', 'null', []):
            self.assertEqual(file_metadata({'fileUrl': value}), {})

    def test_invalid_document_counts_remain_unknown(self):
        for value in (None, 0, -1, 'NaN', 'inf', 1.5, True):
            self.assertIsNone(metadata_pages({'pageCount': value}))
