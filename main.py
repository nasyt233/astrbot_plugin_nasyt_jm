import asyncio
import os
import re
import subprocess

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

# 匹配可省略 "/" 的三个指令：
#   jm 350234 / jm350234 / JM350234 / /jm 350234 -> 下载
#   jv 350234 / jv350234 / /jv 350234             -> 查看详情
#   js 碧蓝档案 / /js 碧蓝档案                     -> 搜索
JM_REGEX = r"(?i)^\s*/?jm\s*(\d+)\b"
JV_REGEX = r"(?i)^\s*/?jv\s*(?:jm\s*)?(\d+)\b"
JS_REGEX = r"(?i)^\s*/?js\s+(.+?)\s*$"
JM_PATTERN = re.compile(JM_REGEX)
JV_PATTERN = re.compile(JV_REGEX)
JS_PATTERN = re.compile(JS_REGEX)


@register("nasyt_jm", "nasyt", "调用 jmcomic 命令行下载、搜索、查看本子详情", "0.1.0")
class NasytJmPlugin(Star):
    def __init__(self, context: Context, config: dict | None = None):
        super().__init__(context)
        self.config = config or {}

    def _download_dir(self) -> str:
        """从 AstrBot 插件配置读取下载目录。"""
        cfg = self.config or {}
        value = str(cfg.get("download_dir", "./downloads") or "").strip()
        return os.path.expanduser(value or "./downloads")

    @staticmethod
    def _message_str(event: AstrMessageEvent) -> str:
        getter = getattr(event, "get_message_str", None)
        if callable(getter):
            return getter()
        return getattr(event, "message_str", "") or ""

    async def _run_jmcomic(self, args: list[str]) -> str:
        """安全执行 jmcomic，参数列表形式，不启用 shell。"""
        try:
            proc = await asyncio.create_subprocess_exec(
                "jmcomic",
                *args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            out = stdout.decode("utf-8", errors="ignore")
            err = stderr.decode("utf-8", errors="ignore")
            combined = (out + err).strip()
            if combined:
                return combined
            if proc.returncode == 0:
                return "✅ 命令执行完成，无输出"
            return f"❌ jmcomic 退出码：{proc.returncode}"
        except FileNotFoundError:
            return "❌ 未找到 jmcomic 命令，请确认 jmcomic 已加入环境变量"
        except Exception as e:
            logger.exception("执行 jmcomic 异常")
            return f"❌ 执行异常: {str(e)}"

    @staticmethod
    def _code_block(text: str) -> str:
        return f"```\n{text}\n```"

    @filter.regex(JM_REGEX)
    async def cmd_jm(self, event: AstrMessageEvent):
        match = JM_PATTERN.match(self._message_str(event))
        if not match:
            return
        album_id = match.group(1)
        download_dir = self._download_dir()
        logger.info(f"[jmcomic jm] 下载 {album_id} -> {download_dir}")
        yield event.plain_result(
            f"📥 开始下载 JM{album_id}，保存到：{download_dir}"
        )
        res = await self._run_jmcomic([album_id, "-o", download_dir])
        yield event.plain_result(self._code_block(res))

    @filter.regex(JV_REGEX)
    async def cmd_jv(self, event: AstrMessageEvent):
        match = JV_PATTERN.match(self._message_str(event))
        if not match:
            return
        album_id = match.group(1)
        logger.info(f"[jmcomic jv] 查看详情 {album_id}")
        res = await self._run_jmcomic(["info", album_id])
        yield event.plain_result(self._code_block(res))

    @filter.regex(JS_REGEX)
    async def cmd_js(self, event: AstrMessageEvent):
        match = JS_PATTERN.match(self._message_str(event))
        if not match:
            return
        keyword = match.group(1).strip()
        logger.info(f"[jmcomic js] 搜索 {keyword}")
        res = await self._run_jmcomic(["search", keyword])
        yield event.plain_result(self._code_block(res))
