# astrbot_plugin_nasyt_jm

基于 [jmcomic](https://github.com/nasyt233/jmcomic) 命令行工具的 AstrBot 本子下载 / 查询插件。

## 指令

指令前的 `/` 可以省略；`jm` 后直接跟数字也能识别。

| 指令 | 示例 | 实际执行 |
| --- | --- | --- |
| 下载 | `jm 350234`、`jm350234`、`JM350234`、`/jm 350234` | `jmcomic 350234 -o <下载目录>` |
| 搜索 | `js 碧蓝档案`、`/js 碧蓝档案` | `jmcomic search 碧蓝档案` |
| 查看详情 | `jv 350234`、`/jv 350234` | `jmcomic info 350234` |

## 配置

在 AstrBot 管理面板的插件配置里设置 **下载目录**（`download_dir`），默认 `./downloads`。
填绝对路径或相对 AstrBot 运行目录的路径均可。

## 依赖

确保 AstrBot 运行环境中可直接执行 `jmcomic`（即已加入 `PATH`）。
