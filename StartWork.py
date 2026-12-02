# -*- coding: utf-8 -*-
# @Time : 2022/3/31 9:30
# @Author : Melon
# @Site :
# @Note :
# @File : StartWork.py
# @Software: PyCharm
import argparse
import json
import logging
import sys
from io import BytesIO

import ZJYMain.init_zjy as mooc_init
import ZJYMain.look_video as mook_video
from update import check_for_updates

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

APP_VERSION = "dev" if "TAG_NAME" in "${TAG_NAME}" else "${TAG_NAME}"

def main(argv=None):
    # Windows 重定向到管道时可能使用 cp1252，中文帮助和日志需显式使用 UTF-8。
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description='职教云课程学习管理')
    parser.add_argument('--check', action='store_true', help='只读检查课程、资源页数与时长，不提交学习进度')
    parser.add_argument('--self-test', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.self_test:
        from Crypto.Cipher import AES
        from mutagen.mp3 import MP3
        cipher = AES.new(b'0123456789abcdef', AES.MODE_ECB)
        sample = b'0123456789abcdef'
        assert cipher.decrypt(cipher.encrypt(sample)) == sample
        audio = MP3(BytesIO((bytes.fromhex('fffb9000') + bytes(413)) * 100))
        assert 2.58 < audio.info.length < 2.64 and not audio.info.sketchy
        print(json.dumps({'ok': True, 'frozen': bool(getattr(sys, 'frozen', False)), 'checks': ['aes', 'mp3']}))
        return 0
    border = "*" * 80
    logger.info(border)
    logger.info("应用程序启动，版本: %s", APP_VERSION)
    logger.info("开源支持: https://github.com/11273/zjy-work-answer")
    logger.info(border)
    if args.check:
        logger.info('当前为只读检查模式，不提交学习进度。')
    check_for_updates(APP_VERSION)
    try:
        jump = int(input("是否有需要跳过的课程 1.是 or 2.否: ") or 2)
        jump_content = None
        if jump == 1:
            print("请输入跳过课程关键字，例如 #设计#思想道德#技术")
            jump_content = input("请输入需要跳过的课程关键字(#电商): ") or ""
        # 使用交互式登录
        session = mooc_init.login_interactive()
        if session:
            result = mook_video.start(session, jump_content=jump_content, dry_run=args.check)
            return 1 if result['failed'] else 0
        else:
            logger.error("❌ 登录失败，程序退出")
    except Exception as error:
        logging.error('运行异常：%s，请检查网络或重新登录。', type(error).__name__)
    if sys.stdin.isatty():
        input("程序结束，如遇错误请重新运行，多次重复错误请提交Github...")
    return 1


if __name__ == "__main__":
    sys.exit(main())
