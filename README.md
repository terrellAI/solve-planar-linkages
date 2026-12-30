# 平面机构 Skill · solve-planar-linkages

从机构图出发，确认刚体与运动副，再用向量、旋转矩阵和几何构造正向求解平面机构。默认交付与机械制图 skill 样式一致的**纯二维单文件离线 HTML**，内部数据采用 gzip+base64 无损压缩；保留独立简图 GIF、每 10° 坐标与验证报告。

## 先打开内置审核页

[打开全部案例与测试结果](assets/builtin/planar_linkages_review.html)

下载 HTML 后可直接在浏览器打开，无需服务、联网或其他附件。模型、求解器、样式、解码器和验证证据均已内联。

| 内容 | 数量 | 范围 |
|---|---:|---|
| 连杆主案例 | 15 | 14 个 `references/examples/` 模型及 1 个已确认机构模型 |
| 尖顶凸轮主案例 | 7 | 对心、左右偏置的两种转向，共 6 项；另有已确认的 20mm 升程案例 |
| 边界验证 | 5 | 零行程 3 项、721 点插值 1 项、不连续行程诊断 1 项 |
| 回归测试 | 以嵌入报告为准 | 恢复的审核基线为 44 项；每次构建记录实际执行数量与结果 |

全部 27 项保留原始模型数值、刚体归属和验证精度。22 个主案例与 5 个边界项分开展示；跳变行程反例禁播并明确诊断。接触切换说明、待验证方向和负例测试不充当额外可播放机构。

### 打开即最大化展示机构

默认进入应用内最大化布局：平面运动区随可用视口自适应铺开，尽量利用窗口空间，并保持机构、有限导轨和必要标注完整可见。选题与播放集中在紧凑操作栏；说明、参数和核验默认收起，可随时展开查看。

页面保留返回“完整页面”的可见入口，退出最大化后可浏览全部内容。这里的最大化是应用布局，不会自动调用浏览器全屏功能。手机按实际可视视口与安全区适配，窗口大小或横竖屏改变时重新布局，操作栏和退出入口始终可达。

### 仅平面视图，沿用机械制图样式

页面样式以机械制图 skill 的 `assets/projection-course.html` 实际 CSS 为基准，继承字体、背景、卡片、边距、圆角、按钮和响应式布局，在 `assets/review-template.html` 中维护。机构、凸轮、反转作图和轨迹都只显示 XY 平面；没有立体/正视切换、透视或示意 Z 装配层。

平面构件参照 UG/NX 运动学仿真的表达：杆件具有明确宽度，同一刚体配色一致，销轴/轴套与滑块独立显示，有限导轨与轴向贯通通道清晰可见。保留播放、角度定位、速度、平面拖动/缩放、轨迹、R/P 符号开关、坐标和报告查看。

刚体归属通过模型与明确的 `presentation` 元数据声明。材料点不增加销轴，线条交叉不增加铰链，直线轨迹不自动添加导轨。所有位置来自原始 XY 求解；平面遮挡顺序不修改连接、尺寸、分支或约束。

### 内部 JSON 无损压缩

构建器将准备嵌入的完整 JSON 转为 UTF-8，以 gzip 压缩后用 base64 放入单个数据包。浏览器解压后解析同一份数据；优先采用原生 `DecompressionStream`，并内联参考技能的 pako 2.1.0 后备解码器与许可声明，离线时两条路径均可用。

验收要求真实解压并与压缩前 JSON **逐字节相等**，同时核对原始长度、SHA-256、案例内容及可操作性。记录同一数据包的原始 JSON、gzip、base64 内嵌字节数和最终 HTML 字节数，不能用不同内容范围的数字计算压缩率。

压缩保留全部案例、测试证据、模型数值、721 点离散输入与参考姿态；0.1° 验证和凸轮轮廓、完整周期及动画帧数保持原精度。原有轨迹重建协议的采样与求解含义也保持一致。解码或完整性检查失败必须报错，不能继续显示通过。

## 能做什么

- 标注机架、构件、铰点、材料点、滑块、R/P 副与待确认关系。
- 使用驱动旋转、两圆交点、圆与直线导轨交点及刚体点变换组织正向计算。
- 检查杆长、运动副、装配分支、周期闭合、有限导轨接合与间隙。
- 默认以 0.1° 间隔采样检查，连续可达性证明另行推导；报告区分采样、连续证明和诊断。
- 输出纯二维离线 HTML；按任务补充每圈 300 帧、每帧 20ms 的简图 GIF，验收 GIF 严格小于 5,000,000 字节。
- 分析已建模的近似/精确直线、Klann 步行、胶片进给等机构，以及尖顶直动盘形凸轮。

固定 R/P 求解器只支持 [模型格式](references/model.md) 中列出的构造原语，不会从任意图片自动识别并求解所有机构。一般闭环、接触切换和未验证变体的支持范围见 [机构目录](references/mechanism-catalog.md)。几何运动检查不等同于碰撞、动力学、负载或强度验证。

## 构建与验证 HTML

构建和数值验证依赖 Python、NumPy、Pillow、mpmath，浏览器求解器对照测试使用 Node.js。在仓库根目录执行，日常任务输出放到仓库之外：

```bash
python -m pip install -r requirements.txt
python -B scripts/build_review.py \
  --out /absolute/task/output/planar_linkages_review.html \
  --save-raw-data /absolute/task/output/review-data.json
python -B scripts/verify_review.py /absolute/task/output/planar_linkages_review.html --root .
```

维护内置页时，将构建输出设为 `assets/builtin/planar_linkages_review.html`。构建器汇总实际模型与验证结果、执行回归测试、压缩数据并嵌入证据；校验器检查恢复的数据、案例、源码快照及体积。源码、模型或测试集合变化后，旧报告不能继续作为本次通过证据。

在具备 Playwright 与 Chromium 的环境检查实际离线浏览器：

```bash
python -B scripts/check_review_browser.py \
  --html /absolute/task/output/planar_linkages_review.html \
  --expected-data /absolute/task/output/review-data.json \
  --out /absolute/task/output/browser-audit
```

`--save-raw-data` 保存本次构建实际送入 gzip 的原始 JSON 字节；浏览器审计通过 `--expected-data` 将解码结果与这份独立文件对照。两条命令使用同一轮构建产物，避免只验证压缩包内部自洽。`review_data.py` 单独输出的目录尚未包含当次完整测试与构建信息，不能替代这份文件。

分别验证原生与内置后备解码路径，确认仅有平面视图，以及案例、角度、播放和报告均可正常使用。审计报告、截图和下载文件写到指定的外部目录。单独执行回归测试可用：

```bash
python -B -m unittest discover -s scripts -p 'test_*.py' -v
```

### 后续新模型

先确认拓扑、建立声明式模型并验证，再在 `scripts/review_data.py` 的案例目录中声明来源、说明、输出点及 `presentation`。明确多铰点刚体与材料点，校验全部点引用，保留原模型数值。生成器核对实际模型文件集合，避免新文件遗漏；浏览器按当前角度直接正向求解。

重新生成完整 JSON、构建压缩 HTML、核对无损解压并查看平面结果后，再更新内置页。不得复用旧页的通过标记或为了体积删减新案例。

## 从行程函数到凸轮动画

对心、左右偏置尖顶直动盘形凸轮共用 `stroke(theta_deg)`，自变量为 `[0,360]` 度；支持顺时针和逆时针输入，通过反转法离散构造完整轮廓。

- 基圆用虚线表达，实际运动、反转导杆描线与行程游标同步，均为二维平面图。
- 反转偏置导杆保持与偏心圆相切，沿导杆量取行程；对心是偏距为零的同一构造。
- 独立检查 0° 与 360° 端点、0.1° 采样及循环接缝，不用取模掩盖不闭合。
- 保留理想尖顶接触，不添加滚子或把接触点画成转动副。

[凸轮输入图、拓扑确认、推导与执行结果](docs/cam-example.md) · [统一接口与适用范围](references/cam.md)

原有 GIF 保留平面简图风格：

![尖顶凸轮简图动画](docs/cam-example/animation.gif)

```bash
python scripts/run_cam.py docs/cam-example/stroke.py \
  --radius 40 --offset 0 --direction counterclockwise --out /absolute/task/output/cam --gif
```

此适配器仅覆盖理想尖顶直动接触运动学。滚子、平底和摆动从动件需要另行推导；接触约束不伪装成固定 R/P JSON 模型。

## 用机构图入门

![用户提供的机构图](docs/mechanism-input.png)

### 拓扑确认图

![本图的带引线拓扑确认图](docs/topology-confirmation.png)

上图为已记录案例确认前的首轮输出。用户随后回复“正确”，确认 ABD 刚体等关系，再继续验证；新图仍需独立确认，字母和刚体归属不能跨模型继承。

执行记录见 [机构图使用指南](docs/usage-example.md)：该模型完成连续可达性、导轨接合、0.1° 采样与 300 帧动画验证。连续证明只适用于对应模型，不能作为其它案例的证明。

![已确认机构的简图 GIF](docs/verified-example/animation.gif)

第一条消息可直接复制：

```text
使用 $solve-planar-linkages 分析我附上的机构图。
先输出带引线的拓扑标注图，区分机架、刚体、R/P 副、滑块、材料点与纯辅助点。
区分 O、A、B、C、D、E 与带下标的姿态标记，不把不同姿态画成新增构件。
不要预设任何字母组合属于同一刚体。
对仍有歧义的刚体归属、导轨方向与归属、输入输出，提出具体确认问题。
本图没有尺寸；拓扑确认后采用明确标注的示例尺寸。
确认后正向求解，输出沿用机械制图 skill 页面样式的纯二维单文件离线 HTML，
保留 R/P 符号、每 10° 坐标和验证报告；内部数据无损压缩并验证解压一致。
```

## 直接运行单个模型与 GIF

```bash
python scripts/run_model.py references/examples/fourbar.json --out /absolute/task/output/fourbar --gif
python scripts/run_model.py references/examples/case_6216.json --out /absolute/task/output/case_6216 --gif
```

输出 `verification.json`、`coordinates_10deg.csv`；加 `--gif` 输出 `animation.gif` 与 `preview.png`。此导出器保留抽象固定铰支、导轨和简图杆件；HTML 使用同一运动学的平面构件及运动副轮廓。

## Skill 文件格式与体积

最终文本交付包采用以下严格门禁，均按十进制字节计算：

| 项目 | 要求 |
|---|---|
| 文件后缀 | `.md`、`.py`、`.js`、`.json`、`.html`、`.txt`，小写、有效 UTF-8，内容与格式对应 |
| 单个文件 | 严格小于 10,000,000 字节 |
| 交付目录 | 不超过 30,000,000 字节 |
| 最终 ZIP | 不超过 3,000,000 字节 |
| 独立 GIF | 严格小于 5,000,000 字节，保留帧数、时长与完整周期 |

源码仓库保留历史原图、GIF、CSV、图标及 YAML 元数据。导出器将非白名单资源的原字节放入 `assets/portable-resources.json`，使用 gzip-base64，记录原路径、原大小与 SHA-256，验证可还原；允许的文本源码仍直接可读。离线 HTML 无需恢复这些资源即可使用，其内部数据压缩单独检查。

```bash
python -B scripts/package_skill.py --root . --out-dir /absolute/task/export/solve-planar-linkages --zip /absolute/task/export/solve-planar-linkages.zip
python -B scripts/delivery_budget.py --root /absolute/task/export/solve-planar-linkages --zip /absolute/task/export/solve-planar-linkages.zip --json
python -B scripts/portable_resources.py --root /absolute/task/export/solve-planar-linkages --check
```

导出目录必须新建或为空且位于源码仓库之外，ZIP 位于源码和导出目录之外。历史文档中的原图与 GIF 在源码仓库中可直接查看；文本交付包可恢复到独立目录：

```bash
python -B scripts/portable_resources.py --root /absolute/task/export/solve-planar-linkages --restore /absolute/task/restored-originals
```

恢复时逐项验证原大小及 SHA-256。日志和截图保存在任务目录，生成后实读文件与压缩包字节数。

## 安装到 Codex

需要安装时，将完整源码仓库克隆到 Codex 的技能发现目录，例如：

```bash
mkdir -p .agents/skills
git clone https://github.com/terrellAI/solve-planar-linkages.git .agents/skills/solve-planar-linkages
python -m pip install -r .agents/skills/solve-planar-linkages/requirements.txt
```

环境使用其他技能目录时，放入其实际扫描的位置。以 `$solve-planar-linkages` 指定技能，并提供机构图、连接关系与尺寸约束。仅下载审核 HTML 不会安装或更新技能。

## 文件索引

| 路径 | 用途 |
|---|---|
| `SKILL.md` | 触发条件、拓扑确认、求解与交付规则 |
| `agents/openai.yaml` | 技能显示信息 |
| `assets/builtin/planar_linkages_review.html` | 数据无损压缩的纯二维离线审核入口 |
| `assets/review-template.html`、`assets/review-player.js` | 机械制图样式、平面交互与报告 |
| `assets/linkage-solver.js`、`assets/cam-solver.js` | 浏览器正向求解 |
| `scripts/review_data.py` | 完整案例、实际验证报告和显式刚体元数据 |
| `scripts/build_review.py`、`scripts/verify_review.py` | HTML 构建、解压一致性与证据校验 |
| `scripts/check_review_browser.py` | 实际离线浏览器审计 |
| `scripts/package_skill.py`、`scripts/delivery_budget.py`、`scripts/portable_resources.py` | 格式导出、体积门禁、原资源恢复 |
| `references/model.md`、`references/geometry.md` | 模型格式、几何推导与边界条件 |
| `references/mechanism-catalog.md` | 案例目录与支持范围 |
| `references/contact-switching.md` | 接触切换机构分析 |
| `references/examples/` | 14 个连杆模型与凸轮行程来源 |
| `docs/verified-example/model.json` | 已确认机构的独立模型 |
| `docs/usage-example.md`、`docs/cam-example.md` | 已记录案例的使用说明 |
