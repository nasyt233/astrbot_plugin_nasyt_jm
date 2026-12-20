import asyncio
import os
import re
import shutil
import subprocess
import time

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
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
AUTO_RECALL_SECONDS = 60
JMCOMIC_INSTALL_URL = "https://raw.gitcode.com/nasyt/jmcomic/raw/main/install.sh"


@register("nasyt_jm", "nasyt", "调用 jmcomic 命令行下载、搜索、查看本子详情", "0.3.0")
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

    def _pack_password_mode(self) -> str:
        value = (
            str((self.config or {}).get("pack_password_mode", "none") or "none")
            .strip()
            .lower()
        )
        if value in ("jm", "jm_id", "id", "本子id", "本子ID", "本子id", "jm号码"):
            return "jm"
        if value in ("custom", "自定义", "custom_password", "自定义密码"):
            return "custom"
        return "none"

    def _pack_password(self, album_id: str) -> str | None:
        mode = self._pack_password_mode()
        if mode == "jm":
            return album_id
        if mode == "custom":
            value = str((self.config or {}).get("pack_password", "") or "").strip()
            return value or None
        return None

    def _send_immediately(self) -> bool:
        return self._config_bool("send_immediately", True)

    def _delete_archive_after(self) -> bool:
        return self._config_bool("delete_archive_after", False)

    def _verbose_download(self) -> bool:
        return self._config_bool("verbose_download", False)

    def _auto_recall(self) -> bool:
        return self._config_bool("auto_recall", True)

    def _recall_seconds(self) -> int:
        try:
            seconds = int((self.config or {}).get("recall_seconds", AUTO_RECALL_SECONDS))
        except (TypeError, ValueError):
            seconds = AUTO_RECALL_SECONDS
        return max(1, seconds)

    @staticmethod
    def _message_str(event: AstrMessageEvent) -> str:
        getter = getattr(event, "get_message_str", None)
        if callable(getter):
            return getter()
        return getattr(event, "message_str", "") or ""

    async def _ensure_jmcomic(self) -> tuple[bool, str]:
        """确保 jmcomic 可用；未安装时自动运行官方安装脚本。"""
        if shutil.which("jmcomic"):
            return True, ""
        try:
            logger.info(f"[jmcomic] 未检测到 jmcomic，开始自动安装：{JMCOMIC_INSTALL_URL}")
            proc = await asyncio.create_subprocess_shell(
                f'curl -fsSL "{JMCOMIC_INSTALL_URL}" | sh',
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            out = (stdout + stderr).decode("utf-8", errors="ignore").strip()
            if proc.returncode != 0:
                return False, f"❌ jmcomic 自动安装失败：{out or proc.returncode}"
            if not shutil.which("jmcomic"):
                return False, "❌ jmcomic 安装脚本执行完成，但仍未在 PATH 中找到 jmcomic"
            logger.info("[jmcomic] 自动安装完成")
            return True, ""
        except Exception as e:
            logger.exception("jmcomic 自动安装异常")
            return False, f"❌ jmcomic 自动安装异常：{e}"

    async def _exec(
        self, args: list[str]
    ) -> tuple[int, str]:
        """安全执行 jmcomic，参数列表形式，不启用 shell。

        返回 (退出码, 合并后的输出)。
        """
        ok, install_error = await self._ensure_jmcomic()
        if not ok:
            return 1, install_error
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
            return 1, "❌ 未找到 jmcomic 命令，请确认 jmcomic 已加入环境变量（已尝试自动安装）"
        except Exception as e:
            logger.exception("执行 jmcomic 异常")
            return 1, f"❌ 执行异常: {str(e)}"

    async def _run_jmcomic(self, args: list[str]) -> str:
        _, output = await self._exec(args)
        return output

    @staticmethod
    def _platform_name(event: AstrMessageEvent) -> str:
        platform = getattr(event, "platform_meta", None)
        return str(getattr(platform, "name", "") or "")

    @staticmethod
    def _extract_message_id(ret: object) -> str | None:
        if ret is None:
            return None
        if isinstance(ret, dict):
            value = ret.get("id") or ret.get("message_id")
            return str(value) if value else None
        for attr in ("id", "message_id"):
            value = getattr(ret, attr, None)
            if value:
                return str(value)
        return None

    def _qq_target(self, event: AstrMessageEvent) -> tuple[str, str, str] | None:
        """返回 QQ 官方 API 的 (scene, openid, channel_id)。

        scene 为 group / c2c / guild，用于选择撤回接口。
        """
        raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
        if raw is None:
            return None
        group_openid = getattr(raw, "group_openid", None)
        channel_id = getattr(raw, "channel_id", None)
        if group_openid:
            return "group", str(group_openid), ""
        if channel_id:
            return "guild", str(channel_id), str(channel_id)
        user_openid = None
        author = getattr(raw, "author", None)
        user_openid = (
            getattr(author, "user_openid", None)
            or getattr(author, "id", None)
            or getattr(raw, "user_openid", None)
        )
        if user_openid:
            return "c2c", str(user_openid), ""
        return None

    async def _recall_message(self, event: AstrMessageEvent, message_id: str) -> None:
        """按平台调用撤回接口。"""
        if self._platform_name(event) == "qq_official":
            await self._recall_qq_official(event, message_id)
            return
        bot = getattr(event, "bot", None)
        if bot is not None:
            action = getattr(bot, "delete_msg", None)
            if callable(action):
                await action(message_id=message_id)
                return
            action = getattr(bot, "call_action", None)
            if callable(action):
                await action("delete_msg", message_id=message_id)
                return
        sender = getattr(event, "send", None)
        if callable(sender):
            try:
                await sender("delete_msg", message_id=message_id)
            except TypeError:
                pass

    async def _recall_qq_official(self, event: AstrMessageEvent, message_id: str) -> None:
        target = self._qq_target(event)
        bot = getattr(event, "bot", None)
        if target is None or bot is None:
            logger.warning("QQ 官方机器人缺少撤回目标或 bot，无法撤回")
            return
        scene, openid, channel_id = target
        action = getattr(bot, "recall_message", None)
        if scene == "guild" and callable(action):
            await action(channel_id=channel_id, message_id=message_id)
            return

        try:
            from botpy.http import Route
        except Exception as e:
            logger.warning(f"QQ 官方撤回失败，缺少 botpy.http: {e}")
            return

        http = getattr(bot, "http", None)
        request = getattr(http, "request", None)
        if not callable(request):
            logger.warning("QQ 官方撤回失败，缺少 bot.http.request")
            return
        if scene == "group":
            route = Route(
                "DELETE",
                "/v2/groups/{group_openid}/messages/{message_id}",
                group_openid=openid,
                message_id=message_id,
            )
        else:
            route = Route(
                "DELETE",
                "/v2/users/{user_openid}/messages/{message_id}",
                user_openid=openid,
                message_id=message_id,
            )
        await request(route)

    async def _recall_after(self, event: AstrMessageEvent, message_id: str | None, delay: int) -> None:
        """延时撤回普通消息；文件消息不会被调用。"""
        if not message_id:
            return
        await asyncio.sleep(delay)
        try:
            await self._recall_message(event, message_id)
        except Exception as e:
            logger.warning(f"撤回消息失败：{e}")

    async def _send_qq_official(self, event: AstrMessageEvent, text: str) -> str | None:
        """通过 QQ 官方事件直接发送文本，并取回消息 ID。

        QQ 官方适配器把 botpy 的发送结果吞掉了，所以这里临时调用
        _post_send_one 来拿到 API 返回的消息对象。
        """
        post_send_one = getattr(event, "_post_send_one", None)
        if not callable(post_send_one):
            return None
        try:
            ret = await post_send_one(MessageChain().message(text))
            # 直接走 _post_send_one 会绕过 AstrBot 的发送标记，这里补上
            if hasattr(event, "_has_send_oper"):
                event._has_send_oper = True
            return self._extract_message_id(ret)
        except Exception as e:
            logger.debug(f"QQ 官方直接发送失败，退回 event.send：{e}")
            return None

    async def _send_and_track(
        self, event: AstrMessageEvent, text: str, recall: bool
    ) -> bool:
        """发送普通文本并在后台安排撤回；返回 True 表示已发送成功，不需要再 yield。"""
        message_id: str | None = None
        if self._platform_name(event) == "qq_official":
            message_id = await self._send_qq_official(event, text)
            if not message_id:
                try:
                    await event.send(MessageChain().message(text))
                    return True
                except Exception as e:
                    logger.debug(f"QQ 官方发送消息失败：{e}")
                    return False
        else:
            try:
                chat_chain = MessageChain().message(text)
                action = getattr(event, "send", None)
                if not callable(action):
                    return False
                ret = await action(chat_chain)
                message_id = self._extract_message_id(ret)
            except Exception as e:
                logger.debug(f"直接发送消息失败，退回管线发送：{e}")
                return False

        if recall and self._auto_recall() and message_id is not None:
            asyncio.create_task(
                self._recall_after(event, message_id, self._recall_seconds())
            )
        # 已成功发送；有的平台（如 webchat）没有返回 message_id，此时无法撤回
        return True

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

    def _format_download_detail(self, text: str) -> str:
        """保留 jmcomic 的下载详细信息，去掉会暴露本地保存路径的进度首行。"""
        lines = []
        for line in text.splitlines():
            if line.strip().startswith("==>"):
                continue
            if not line.strip():
                continue
            lines.append(line.rstrip())
        return self._code_block("\n".join(lines)) if lines else "✅ 下载完成"

    @staticmethod
    def _remove_archive(archive: str) -> None:
        """只删除打包生成的归档文件，不改动下载目录里的图片。"""
        try:
            if os.path.isfile(archive):
                os.remove(archive)
        except OSError as e:
            logger.warning(f"删除归档文件失败：{archive}: {e}")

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

        if not await self._send_and_track(event, f"📥 开始下载 JM{album_id}", True):
            yield event.plain_result(f"📥 开始下载 JM{album_id}")
        before = self._snapshot(download_dir)

        args = [album_id, "-o", download_dir]
        pack_format = None
        if self._pack_enabled():
            pack_format = self._pack_format()
            args += ["--pack", pack_format]
            password = self._pack_password(album_id)
            if password:
                args += ["--password", password]

        code, res = await self._exec(args)
        after = self._snapshot(download_dir)
        pages, size = self._summary(before, after)
        done_pages, _ = self._report_stats(res)

        if code == 0 and (pages > 0 or done_pages > 0 or "完成:" in res):
            if pages > 0:
                summary = f"✅ 下载完成：{pages} 页，共 {self._format_size(size)}"
            elif done_pages > 0:
                summary = f"✅ 下载完成：{done_pages} 页"
            else:
                summary = "✅ 下载完成：已是最新（没有新增文件）"
            if not await self._send_and_track(event, summary, False):
                yield event.plain_result(summary)
        else:
            if not await self._send_and_track(event, res, True):
                yield event.plain_result(self._code_block(res))
            return

        if self._verbose_download():
            detail = self._format_download_detail(res)
            if not await self._send_and_track(event, detail, True):
                yield event.plain_result(detail)

        if not pack_format:
            return
        archive = self._archive_path(res)
        if not archive:
            msg = "⚠️ 未找到打包生成的归档文件"
            if not await self._send_and_track(event, msg, True):
                yield event.plain_result(msg)
            return
        archive = os.path.abspath(archive)
        if not os.path.isfile(archive):
            msg = f"⚠️ 归档文件不存在：{archive}"
            if not await self._send_and_track(event, msg, True):
                yield event.plain_result(msg)
            return
        archive_size = os.path.getsize(archive)
        msg = f"✅ 打包完成：{os.path.basename(archive)}，共 {self._format_size(archive_size)}"
        if not await self._send_and_track(event, msg, True):
            yield event.plain_result(msg)
        if not self._send_immediately():
            if self._delete_archive_after():
                self._remove_archive(archive)
            return
        try:
            # 交给 handle，发送完成后只删除归档文件，不改动下载目录里的图片
            yield event.chain_result(
                [File(name=os.path.basename(archive), file=archive)]
            )
        except Exception as e:
            logger.exception("发送归档文件失败")
            yield event.plain_result(f"⚠️ 发送归档文件失败：{e}")
        else:
            if self._delete_archive_after():
                self._remove_archive(archive)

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
        text = self._code_block(res)
        if not await self._send_and_track(event, text, True):
            yield event.plain_result(text)
