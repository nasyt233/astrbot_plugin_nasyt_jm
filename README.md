# astrbot_plugin_nasyt_jm

基于 [jmcomic](https://github.com/nasyt233/jmcomic) 命令行工具的 AstrBot 本子下载 / 查询插件。

## 指令

指令前的 `/` 可以省略；`jm` 后直接跟数字也能识别。

| 指令 | 示例 | 实际执行 |
| --- | --- | --- |
| 下载 | `jm 350234`、`jm350234`、`JM350234`、`/jm 350234` | `jmcomic 350234 -o <下载目录> [--pack zip\|pdf]` |
| 搜索 | `js 碧蓝档案`、`/js 碧蓝档案` | `jmcomic search 碧蓝档案` |
| 查看详情 | `jv 350234`、`/jv 350234` | `jmcomic info 350234` |

下载完成后会提示本次统计到的页数和大小，不显示保存路径。

## 配置

在 AstrBot 管理面板的插件配置里设置：

| 配置项 | 类型 | 说明 |
| --- | --- | --- |
| `download_dir` | 字符串 | 下载目录，默认 `./downloads` |
| `pack_cbz` | 布尔 | 是否打包，开启后下载完成自动打包 |
| `pack_format` | 字符串 | 打包格式，可选 `zip` 或 `pdf`，默认 `zip` |
| `pack_password_mode` | 字符串 | 打包密码方式：`none` 不加密、`jm` 使用下载的 JM 号码、`custom` 自定义密码 |
| `pack_password` | 字符串 | 自定义打包密码，仅在 `pack_password_mode` 为 `custom` 时使用 |
| `send_immediately` | 布尔 | 是否立即发送，开启后打包完成直接发送归档文件 |
| `auto_recall` | 布尔 | 是否自动撤回普通消息，默认开启 |
| `recall_seconds` | 整数 | 普通消息发送后多少秒撤回，默认 60 秒 |
| `verbose_download` | 布尔 | 是否输出下载详细信息，默认关闭 |
| `delete_archive_after` | 布尔 | 打包后删除归档文件，只删除 ZIP/PDF，不动下载目录；开启立即发送时在发送完成后删除 |

下载进度、打包提示、搜索结果会按 `recall_seconds` 定时撤回；下载完成汇总和归档文件保留，不会撤回。

## 依赖

插件会自动检测 `jmcomic` 是否可用；未安装时会自动执行：

```sh
curl -fsSL https://raw.gitcode.com/nasyt/jmcomic/raw/main/install.sh | sh
```

安装完成后即可继续下载、搜索或查看详情。
