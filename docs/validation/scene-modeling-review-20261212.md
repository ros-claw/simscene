# SimScene 开发回顾与场景建模调研

2026 年 12 月 12 日 · 基线 [f15588a](https://github.com/ros-claw/simscene/commit/f15588a) · 本轮源码 [1b0fc88](https://github.com/ros-claw/simscene/commit/1b0fc881dc6d607183c84ae7996f49cc272098b2)

**最值得补齐的是从描述到可检查布局的过程。** “把面包放在梨左边，杯子放在梨后方，右边留空”已经包含足够的空间意图。过去，智能体还要猜物体原点、坐标、距离，或多次采样。本轮让它表达关系，由程序根据实物尺寸和禁放区求解。再用两个不同尺寸、不同物品组合的桌景检查这条路径。

| 第一套 · 36 × 30 cm | 第二套 · 50 × 38 cm |
| --- | --- |
| ![桃子与梨在前排，玛芬与番茄在后排](../media/daily-tabletop.jpg) | ![早餐面包和梨在前排，麦片碗与咖啡杯在后排](../media/daily-breakfast.jpg) |
| NVIDIA USDCraft Daily 的四个模型 | 三个 Physicl 模型和一只 Daily 的梨 |

两图均使用导出的 USD 和 Blender 4.5.15 Cycles 进行 CPU 渲染。预览脚本添加布光、相机和地面，给台板应用原配色。模型保持原尺寸，视觉副本移除了物理配置并将依赖本地化。早餐图中的餐具和面包署名为 Asset by Physicl (physicl.ai), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。详见[来源与改动](../../OPEN_SOURCE_NOTICES.md)。

[中文复现步骤](../快速开始.md) · [完整示例](../../examples/daily_tabletop/README.md) · [实测数据](daily-tabletop-evidence.json) · [布局接口](../scene-layout.md)

## 1. 已经具备哪些能力

| 开发阶段 | 可以复用的成果 | 仍需面对的限制 |
| --- | --- | --- |
| [早期视频和测量](https://github.com/ros-claw/simscene/commit/b3d67cf) 到 [连锁场景](https://github.com/ros-claw/simscene/commit/7a51df9) | 原生采集、放置测量、重复试验和负对照，使成片可以追溯到运行记录 | 一条成功影片只覆盖其具体资产、输入和镜头 |
| [V2 目录与配方](https://github.com/ros-claw/simscene/commit/599a90e) 到 [布局采样](https://github.com/ros-claw/simscene/commit/b218881) | 按需获取、持久准备任务、内容锁、可编辑操作、独立的 scene_synthesizer 后端 | 支撑面能限制落点，物体之间的前后、对齐和远近仍需额外表达 |
| [恢复交付](https://github.com/ros-claw/simscene/pull/2)、[首次交付](https://github.com/ros-claw/simscene/pull/4)、[台面迁移](https://github.com/ros-claw/simscene/pull/5) 和 [冷索引](https://github.com/ros-claw/simscene/pull/6) | 机器等待、原作业恢复、GSO 台面、实测接触和静置证据、显式刷新索引 | [旧版 36 次会话研究](catalog-efficiency.md)中，四对严格成功任务的 token 比中位数为 1.1201。不能据此宣传节省费用 |
| [来源扩展](https://github.com/ros-claw/simscene/pull/7) 和 [抽屉交付](https://github.com/ros-claw/simscene/pull/8) | NeoWorld 的三种指定机构、ArtVIP 两个铰链、MolmoSpaces 台面正负对照、Amara 轻目录已有记录 | 各类证据覆盖的对象不同。具体实例和条件见[能力表](catalog-capabilities.md) |

当前注册表有 13 个来源，5 个 enabled、8 个 audited，默认仍是 3 个。`audited` 说明有明确的接入边界。单件资产的可准备性、接触和运动结果应分别查询。公开下载包 dev.2 与本轮 dev.3 源码应分开复现。

## 2. 从其他场景建模项目学到了什么

以下是对公开论文、项目与实现说明的取舍。没有运行对方的完整模型或做跨项目性能排名，没有复制第三方实现。

| 参考项目 | 设计启发 | 在 SimScene 中的处理 |
| --- | --- | --- |
| [Holodeck](https://arxiv.org/abs/2312.09067) | 语言负责提出合理对象和相对关系，后端落实位置 | 让智能体输出成对关系，保留每条关系的实测值。自然语言理解仍由客户端承担 |
| [Infinigen Indoors](https://arxiv.org/abs/2406.11824) | 用明确的约束表达场景组合要求，由求解器处理相互依赖 | 对单个水平支撑面使用米制差分约束。全部规则都必须通过，暂不做风格偏好加权 |
| [SceneSmith](https://github.com/nepfaff/scenesmith) | 区分房间、家具和小物体等不同层次的决策 | 先锁定支撑面，再安排物体。物体准备、布局、观测可以分别复核。整屋层级规划仍待开发 |
| [RoboCasa](https://robocasa.ai/docs/build/html/assets/scenes.html) | 分离布局定义、物件与样式 | 同一组前后排关系换一套资产和台板，单独记录尺寸、间距和材质来源 |
| [SceneCode](https://scene-code.github.io/) | 把场景表示成可继续修改的结构化程序 | 输出既有 `place_on` 操作、场景修订号和来源绑定。应用前可审查，保留局部修改能力 |
| [Scenethesis](https://arxiv.org/abs/2505.02836) | 从初排走向视觉反馈与姿态修正 | 规划后在副本重测，再独立打开 USD 并看渲染结果。物理松弛和自动视觉评审尚未实现 |
| [HoloCode](https://arxiv.org/abs/2612.11499) | 将物体组装、可执行描述和反馈联系起来 | 将选择锁、关系、验收条件分文件保存。故意损坏贴图验证检查能否识别错误 |
| [RoboGen](https://robogen-ai.github.io/) | 将任务提出、场景生成和任务监督拆开 | 以独立的行列、间距和留白条件验收导出结果。没有加入策略训练 |

## 3. 资产来源筛选

优先判断能否以稳定 ID 锁定一个对象、能否仅获取必要文件、归属信息是否随对象保留、原始层和贴图能否打开。最后再判断当前能力能否支持该对象承担的角色。

| 来源 | 本轮核查 | 决定 |
| --- | --- | --- |
| [NVIDIA USDCraft Daily](https://huggingface.co/datasets/nvidia/USDCraft-Daily-10K/tree/132c66e15cc7dec16ee327d0db312d591319ec33) | 5,622,587 字节的 CSV，实际 8,000 行、2,496 类、12 个家族。1,389 行只声明 RIGID，其中 709 行同时满足单部件、单刚体、无关节 | 显式来源 `usdcraft-daily` 支持中英文类别检索。只开放[桃子、梨、玛芬、番茄、瑜伽砖](../../src/simscene/catalog/data/usdcraft_daily.yaml)的视觉准备。其余 7,995 行只提供元数据 |
| [Physicl SimReady](https://huggingface.co/datasets/physicl/simready-assets/tree/7f093aba7523e6f727e4c4a9048ff14a9c9657bd) | 数据卡列出 255 件。逐包核对入口、文件清单、纹理、嵌套层与两份 NOTICE。入口清单使用 Windows 分隔符，登记经核实的实际路径 | 显式来源 `physicl-simready` 内置[三条独立记录](../../src/simscene/catalog/data/physicl.yaml)。搜索不联网，选中后按包获取。保留署名和修改说明 |
| [Rigyd](https://huggingface.co/datasets/rigyd/simready-manipulation-assets/tree/be904fe37e591f1419f155456e0809844fd4b8fd) | 索引和数据卡包含 50 套可操作物件，部分有独立可取出的零件 | 优先研究家电、装配类中的一个简单样本。需先表示自由部件、关节子树与接触对照，当前未注册 |
| [NVIDIA NuRec](https://huggingface.co/datasets/nvidia/PhysicalAI-Robotics-NuRec) | 重建环境，部分场景另带碰撞网格与占据图 | 适合将来验证室内背景、尺度和通行区。获取粒度、支撑面与单件目录不同，暂缓 |
| [LeRobot robot-usds](https://huggingface.co/datasets/lerobot/robot-usds) | 模型关节、连杆与 URDF 名称有对应关系 | 可做机器人映射候选。控制、极限、初始姿态和碰撞需要专用验证，暂缓 |

Daily 的物理字段保留为 `declared_*`，用来发现候选。即使标为 RIGID，也没有自动获得刚体资格。两个来源仅接受 `visual_prop_v1`、原尺寸和 `replace_visual_only`。准备中保留原始包，视觉层移除源物理，包含当前 OpenUSD 插件未注册的 PhysX API 标记。既有物理、GLB 和其他来源的准备路径保留原运行时要求。

## 4. 实现和实际检查

1. **检索先做可准备性过滤。** 在真实索引中，`RIGID` 先截断到 100 个候选再过滤时返回 0 件。将选定 ID 限制前移至 SQLite 查询后，返回 5 件。`F05` 从 2 件变为 4 件。对 SQLite 全文检索与文本回退均有[回归测试](../../tests/test_catalog_daily.py)。这个结果只衡量指定筛选器的召回。
2. **布局保留已有入口。** `scene_plan_layout` 省略 `relations` 会继续使用独立的 scene_synthesizer 1.15.0。显式传入列表才使用[内置求解器](../../src/simscene/layout_relations.py)。左右、前后、同行、同列和邻近依据支撑面的局部坐标。`near` 限制两个轴上各自的边缘距离。保持原朝向，遇到包围盒重叠再枚举分离方向。最多 8 件、32 条关系、2,048 个搜索节点。达到上限返回“可行性未知”。
3. **检查与计划分开。** 禁止扩大已测支撑面、改变高度或移除原禁放区。规划器对副本执行操作再重测。[示例脚本](../../examples/daily_tabletop/build.py)通过本地 stdio MCP 调用搜索、计划、持久准备、等待、编辑和导出，然后直接打开 USD。从最终边界检查行列、间距、台面高度和最右侧 6 cm 留白，并核对每个物体引用的贴图哈希。没有根据输出坐标倒填期望位置。
4. **加入视觉复核。** 初选的 `basic_bowl_1153adc8` 虽能放下，但渲染可见鱼骨图案和高脚支架，容易被理解为宠物碗。最终锁定直径 15.9 cm、高 5.4 cm 的 `cereal_bowl_5fcfcc3e`。这类用途偏差需要在选择阶段看图。第一套场景中的桃子和番茄材质仍较简化。

| 独立构建 | 模型和必要文件 | 前排横向间隙 | 右列纵向间隙 | 关系 | 搜索节点 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 水果与玛芬 | 8,929,679 B | 23.83 mm | 18.00 mm | 9/9 | 1 |
| 跨来源早餐 | 12,028,510 B | 50.85 mm | 68.37 mm | 9/9 | 3 |

两次均使用全新目录，各单独刷新一次 Daily 索引，索引开销未计入上表。两套场景共用梨，共有 7 件不同物体。瑜伽砖另走一次独立准备，合计 8 件。重复准备全部命中缓存，实际模型下载为 0 字节。另用干净 Python 3.10 环境安装构建的 wheel，重新下载并跑完两例。使用 Git 2.34.1 从 GitHub 稀疏检出代码与示例（安装前约 3.7 MiB），在 Python 3.11 和独立 PyPI 配置下按快速开始复跑早餐桌。三次复跑的来源清单哈希、下载字节、边界和关系值都与各自初次导出一致。替换临时副本的梨贴图字节后，OpenUSD 0.25.11 和 0.26.5 下的导出复核都拒绝了两套副本。场景的材质数量自动统计仍报告未知。以上检查未覆盖任意材质的渲染一致性。

**材质兼容性。** 标准 usd-core 0.26.5 的着色器注册表没有早餐资产引用的 9 个 MaterialX 节点定义。完整导出保留这些节点。`tabletop-preview.usda` 单独覆盖 MaterialX 分支，检查每个可见网格绑定的 UsdPreviewSurface。两套预览分别有 11 和 6 个可见网格。用同一组 27 个 OpenUSD 验证器检查两套预览，均无报错。预览与完整导出的边界和纹理哈希一致。

**补充测试。** 对 500 个使用整数厘米边界、间距和半尺寸的小型三物体问题，单独穷举网格解。186 个可行、314 个不可行，结果与求解器一致。另一次 Python 3.12 CI 的 HTTP 夹具单次超出 0.5 秒，未能确定当次调度原因。注册表按文件内容复用解析，仍逐次读取字节并返回独立副本。本机重复加载平均耗时从约 61 ms 降至约 0.85 ms。保留原 HTTP 时限，本地 20 次连续运行均在时限内。该结果仅描述本机负载。

**复核边界。** 本轮没有新 Isaac 动力学结论。主机加载的 NVIDIA 驱动与 NVML 版本不同，且共享内存可用空间为 0。实际准备探针停止在共享内存初始化。`simscene doctor` 已加入这两项诊断。一组额外的旧 SDK 配对归档因系统 Python 文件哈希变化而未通过运行输入校验，开发前基线也复现了同样结果。保留旧锁和检查条件。没有对旧记录重新授予通过状态。

## 5. 下一步优先级和完成条件

| 优先级 | 当前不足 | 可以验收的下一步 |
| --- | --- | --- |
| P0 | 描述到角色、查询和约束还依赖智能体，示例锁定了具体物件 | 用独立的中英文新描述，加入不合用途的同名物件、台面过小和来源失效对照。记录首次选对率、无解判断和人工纠正次数 |
| P0 | 包围盒只能判断几何摆放，杯把、容器空腔和开合扫掠会误导选择 | 恢复仿真主机后，从已有刚体配方开始。固定台面、物体和姿态，做有无支撑的配对运行，再比较接触、漂移和静置。每件新增物体单独申请物理资格 |
| P1 | 当前只处理一层支撑与固定朝向 | 用已验证的抽屉与独立载荷记录运动包络，要求规划器提前拒绝侵入包络的障碍物，并用完整开合轨迹复查 |
| P1 | 未测量新版真实客户端交付率和开销 | 固定客户端、工具和预算，记录完整作业 ID、视觉复核、失败与重试。仅在同等验收质量下比较 token 与耗时 |
| P2 | 关节与可取出部件混合的来源缺少角色模型 | 先完成一个 Rigyd 家电或装配件的独立部件与接触验证，再决定是否增加该来源 |

这里优先验证跨对象、跨描述的成功率。继续增加目录行数的价值取决于它能否提高选对、摆对和验证通过的比例。
