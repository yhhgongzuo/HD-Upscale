## 运行环境边界

- Windows：本包内置 x64 原版资源；不宣称 ARM 原生支持，ARM 机器需另行验证其 x64 兼容运行环境。
- macOS：提供 Intel、Apple Silicon 官方 ART 及匹配 Python/Pillow。DMG 文件名标注的是官方构建环境，不直接当成最低系统版本。使用系统 hdiutil 只读挂载并复制应用到本技能缓存，不写入 /Applications。不删除 quarantine，不关闭 Gatekeeper；系统拦截时如实反馈，由用户通过系统允许的方式处理。
- Linux：提供 glibc x64/ARM64 原生发行包；musl/Alpine、缺少图形相关动态库、noexec 沙箱等不能保证运行。使用官方 CLI 包装器，无需打开图形窗口；自检失败时报告缺失依赖，不宣称已完成安装。
- 平台既无程序执行权限、也无可用外部处理服务时，反馈缺少图片后处理能力。生图 API 不能替代 ART 运行环境。
- Mac/Linux 的资源完整性已检查不等于本包已完成这些平台的实机图像验证。用户环境 `doctor` 必须通过。发布时实际验证范围见 `验证说明.md`。


- iPhone、iPad、Android 和其他客户端先确定 Agent 的实际执行端。若已绑定有权限的桌面端或云工作区，按该执行端的系统安装，并在同一环境完成输入、回件和交付。仅本地 iOS、iPadOS、Android Bionic 无匹配 ART 和 Python，不能把 Android 当作 glibc Linux。不得自行上传用户图片至第三方或开通远端服务。没有兼容执行端则报告具体限制。
- 资源见 `assets/resources.json`，默认缓存为用户缓存目录，可用 `AHUI_HD_CACHE` 指向可写位置。Unix 需 sh、tar、sha256sum 或 shasum，Mac 还需 hdiutil、ditto。按系统要求使用短路径，不修改全局 PATH、Python 或安全设置。
- 完整 ZIP 约 850 MB，解压约 1.1 GB。临时解压、安装、缓存和已有备份需要额外空间。附件超限时用宿主可读的本地文件路径或已授权的文件空间。不要只提取入口文件。
