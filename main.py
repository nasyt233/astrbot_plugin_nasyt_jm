import asyncio
import os
import re
import subprocess

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import File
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
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".gif")


@register("nasyt_jm", "nasyt", "调用 jmcomic 命令行下载、搜索、查看本子详情", "0.1.0")
class NasytJmPlugin(Star):
    def __init__(self, context: Context, config: dict | None = None):
        super().__init__(context)
        self.config = config or {}

    def _config_bool(self, key: str, default: bool) -> bool:
        value = (self.config or {}).get(key, default)
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on", "是", "开启")
        return bool(value)

    def _download_dir(self) -> str:
        """从 AstrBot 插件配置读取下载目录。"""
        cfg = self.config or {}
        value = str(cfg.get("download_dir", "./downloads") or "").strip()
        return os.path.expanduser(value or "./downloads")

    def _pack_enabled(self) -> bool:
        return self._config_bool("pack_cbz", False)

    def _pack_format(self) -> str:
        value = str((self.config or {}).get("pack_format", "zip") or "zip").strip().lower()
        return "pdf" if value == "pdf" else "zip"

    def _send_immediately(self) -> bool:
        return self._config_bool("send_immediately", True)

    @staticmethod
    def _message_str(event: AstrMessageEvent) -> str:
        getter = getattr(event, "get_message_str", None)
        if callable(getter):
            return getter()
        return getattr(event, "message_str", "") or ""

    async def _exec(
        self, args: list[str]
    ) -> tuple[int, str]:
        """安全执行 jmcomic，参数列表形式，不启用 shell。

        返回 (退出码, 合并后的输出)。
        """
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
            if not combined:
                combined = "✅ 命令执行完成，无输出" if proc.returncode == 0 else f"❌ jmcomic 退出码：{proc.returncode}"
            return proc.returncode or 0, combined
        except FileNotFoundError:
            return 1, "❌ 未找到 jmcomic 命令，请确认 jmcomic 已加入环境变量"
        except Exception as e:
            logger.exception("执行 jmcomic 异常")
            return 1, f"❌ 执行异常: {str(e)}"

    async def _run_jmcomic(self, args: list[str]) -> str:
        _, output = await self._exec(args)
        return output

    @staticmethod
    def _snapshot(directory: str) -> dict[str, tuple[int, int]]:
        """记录目录下图片的 (修改时间, 大小)，用于计算本次下载统计。"""
        snapshot: dict[str, tuple[int, int]] = {}
        try:
            for root, _, files in os.walk(directory):
                for name in files:
                    if not name.lower().endswith(IMAGE_EXTENSIONS):
                        continue
                    full = os.path.join(root, name)
                    try:
                        st = os.stat(full)
                    except OSError:
                        continue
                    snapshot[os.path.abspath(full)] = (st.st_mtime_ns, st.st_size)
        except OSError:
            pass
        return snapshot

    @staticmethod
    def _format_size(size: int) -> str:
        units = ["B", "KB", "MB", "GB"]
        value = float(size)
        unit = 0
        while value >= 1024 and unit < len(units) - 1:
            value /= 1024
            unit += 1
        if unit == 0:
            return f"{int(value)} {units[unit]}"
        return f"{value:.1f} {units[unit]}"

    def _summary(self, before: dict[str, tuple[int, int]], after: dict[str, tuple[int, int]]) -> tuple[int, int]:
        """统计本次新增或更新的图片数量与总大小。"""
        pages = 0
        size = 0
        for path, (mtime, file_size) in after.items():
            old = before.get(path)
            if old is None or old != (mtime, file_size):
                pages += 1
                size += file_size
        return pages, size

    @staticmethod
    def _report_stats(text: str) -> tuple[int, int | None]:
        """从 jmcomic 的“完成: N 张图片”输出中解析页数。"""
        match = re.search(r"完成:\s*(\d+)\s*张图片", text)
        if not match:
            return 0, None
        return int(match.group(1)), None

    @staticmethod
    def _archive_path(text: str) -> str | None:
        """从 jmcomic 的打包输出中解析生成的归档文件路径。"""
        match = re.search(r"打包:\s*([^（\n]+)", text)
        if match:
            return match.group(1).strip()
        match = re.search(r"已打包:\s*([^（\n]+)", text)
        if match:
            return match.group(1).strip()
        return None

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
        yield event.plain_result(f"📥 开始下载 JM{album_id}")
        before = self._snapshot(download_dir)

        args = [album_id, "-o", download_dir]
        pack_format = None
        if self._pack_enabled():
            pack_format = self._pack_format()
            args += ["--pack", pack_format]
            yield event.plain_result(f"📦 下载完成后打包为 {pack_format.upper()}")

        code, res = await self._exec(args)
        after = self._snapshot(download_dir)
        pages, size = self._summary(before, after)
        done_pages, _ = self._report_stats(res)

        if code == 0 and (pages > 0 or done_pages > 0 or "完成:" in res):
            if pages > 0:
                yield event.plain_result(
                    f"✅ 下载完成：{pages} 页，共 {self._format_size(size)}"
                )
            elif done_pages > 0:
                yield event.plain_result(f"✅ 下载完成：{done_pages} 页")
            else:
                yield event.plain_result("✅ 下载完成：已是最新（没有新增文件）")
        else:
            yield event.plain_result(self._code_block(res))
            return

        if not pack_format:
            return
        archive = self._archive_path(res)
        if not archive:
            yield event.plain_result("⚠️ 未找到打包生成的归档文件")
            return
        archive = os.path.abspath(archive)
        if not os.path.isfile(archive):
            yield event.plain_result(f"⚠️ 归档文件不存在：{archive}")
            return
        archive_size = os.path.getsize(archive)
        yield event.plain_result(
            f"✅ 打包完成：{os.path.basename(archive)}，共 {self._format_size(archive_size)}"
        )
        if not self._send_immediately():
            return
        try:
            yield event.chain_result([File(name=os.path.basename(archive), file=archive)])
        except Exception as e:
            logger.exception("发送归档文件失败")
            yield event.plain_result(f"⚠️ 发送归档文件失败：{e}")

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
