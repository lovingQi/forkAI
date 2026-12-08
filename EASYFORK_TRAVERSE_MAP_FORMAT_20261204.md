# EasyFork 对接 Traverse：三维地图工程格式与实机验收

日期：2026-12-04。适用车辆：172.10.25.151，Jarvis 2.8.2 配套的新版 Traverse。
本文交付格式和接入约定，不包含 EasyFork 程序改动。测试没有切换生产地图、启用定位或发送运动指令。

## 1. 最终约定

采用与当前 RoboSpace 一致的 **`project.json` schema 2 + 单文件 `mapping_state.mcap`**。
引擎输出原始地图文件和 `ResultManifest`；**EasyFork 负责组装外层 `project.json` 和工程包**。
引擎返回的清单不是 `project.json`，也不能把清单原样改名当作工程入口。

| 层次 | 当前值 | 含义 |
| --- | --- | --- |
| 产品版本 | Jarvis 2.8.2 | 不能单凭产品版本判断地图容器格式 |
| 安装引擎 build_id | `jarvis-2.8.2-traverse-baa336c9-schema2-arm64-151` | 本次实测二进制 |
| RPC 协议 | 1.9 | 应通过 GetServerInfo 检查 |
| 工程入口 | `schemaVersion: 2` | 应用层地图工程结构 |
| 建图状态容器 | MCAP，profile `traverse.mapping-state.v1` | 单文件状态，不是目录或 ZIP |
| Traverse 状态语义 | `format_version: 13` | 状态内容版本，与工程 schema 独立 |

旧目录状态也可能写着语义版本 13，因此不能仅凭 13 判断新旧格式。
不继续输出 schema 1、`map_project/`、`current/`、`v000001/` 等旧状态结构。
不通过给旧目录改名为 `.mcap` 进行迁移。

## 2. 交付目录与使用场景

### 完整工程：保存、导入、继续扩建

```text
project.json
map_2d.json
global.pcd
mapping_state.mcap
```

### 运行地图：部署导航与定位

```text
project.json
map_2d.json
global.pcd
```

运行地图的 `representations` 同时移除 `engine-state` 项。定位使用工程身份和点云，
不依赖 MCAP。没有有效 MCAP 的运行地图不能用于继续扩建。
ZIP 根目录直接放上述文件，不能多套一个工程目录；应用资产数据库或内部
`manifest.json` 不属于便携工程入口。

### 分块点云工程

```text
project.json
map_2d.json
pointcloud_map_metadata.json
pointcloud_map/
  <索引声明的分块文件>.pcd
mapping_state.mcap                  # 仅完整工程有此文件
```

分块形式替换全局 `global.pcd`，三维 representation 变为：

```json
{"role":"localization-map-3d","kind":"map-metadata","path":"pointcloud_map_metadata.json"}
```

保留引擎生成的索引及其引用的全部分块，保持相对路径；不要手工生成索引，不要把
每个分块作为独立三维 representation 加入入口。目录只用于组织文件，状态产物仍是普通文件。
151 当前配置采用全局点云；本次新鲜导出测试针对全局形式。

## 3. `project.json` 完整示例

下例与本次实测工程一致；实际业务需使用自己的资产 ID、名称及状态元数据。

```json
{
  "schemaVersion": 2,
  "projectId": "151-probe",
  "name": "151-probe",
  "localization": {
    "format_version": 13,
    "map_id": "151-profile-validation",
    "version": 1,
    "coordinate_frame": "map"
  },
  "representations": [
    {
      "role": "navigation-map-2d",
      "kind": "localization-map-2d",
      "path": "map_2d.json"
    },
    {
      "role": "localization-map-3d",
      "kind": "point-cloud",
      "path": "global.pcd"
    },
    {
      "role": "engine-state",
      "kind": "engine-state",
      "path": "mapping_state.mcap"
    }
  ],
  "map2dFromLocalization": {"txMm": 0, "tyMm": 0, "yawRad": 0}
}
```

| 字段 | 来源与使用规则 |
| --- | --- |
| `projectId` | 应用的工程资产 ID，不等同于引擎 `map_id` |
| `name` | 应用显示名称 |
| `localization` | 从实际输出 MCAP 的状态元数据提取，不能靠文件夹名推断 |
| `format_version` | 当前必须为 13；与状态一致 |
| `map_id` | 引擎地图身份，原样保留 |
| `version` | 引擎版本，正整数；扩建后不能固定填 1 |
| `coordinate_frame` | 当前为 `map`，与状态一致 |
| `georeference` | 状态存在地理配准信息时保留在 localization 内；本车样例没有 |
| `representations` | 每项仅按协议写 role、kind、path；不要塞入 RPC 的 entry_type 等字段 |
| `map2dFromLocalization` | 三维定位坐标 L 到二维导航坐标 M 的变换 T_M_L |

### map2dFromLocalization：明确从哪里转换到哪里

定义两个坐标系：

- **L：三维定位地图坐标系**，Traverse 定位输出机器人位姿所在的地图坐标系。
- **M：二维导航地图坐标系**，`map_2d.json` 使用的物理地图坐标系，不是界面像素坐标系。

`map2dFromLocalization` 表示 **L → M** 的坐标变换，记为 `T_M←L`。
也可以读作：**三维定位坐标系 L 在二维导航地图坐标系 M 下的位姿**。
它不是机器人位姿，也不是雷达到机器人的安装外参。

| 参数 | 明确的物理含义 | 单位 |
| --- | --- | --- |
| `txMm` | 三维定位原点 O_L 在二维地图坐标系 M 下的 X 坐标 | 毫米 |
| `tyMm` | 三维定位原点 O_L 在二维地图坐标系 M 下的 Y 坐标 | 毫米 |
| `yawRad` | L 相对于 M 的朝向，即从 M 的 +X 轴转向 L 的 +X 轴的角度 | 弧度 |

正旋转绕 +Z 轴按右手规则定义：从 +Z 一侧朝原点看，为逆时针。
变换方向和计算顺序为：先旋转 L 中的坐标，再加上用 M 表达的原点平移。

```text
三维定位坐标 L  ── T_M←L（map2dFromLocalization）──>  二维导航坐标 M

x_M = cos(yawRad) * x_L - sin(yawRad) * y_L + txMm
y_M = sin(yawRad) * x_L + cos(yawRad) * y_L + tyMm
theta_M = normalize(theta_L + yawRad)
```

上式位置全部使用毫米，角度全部使用弧度；normalize 表示将角度归一化到调用端约定的周期范围。
Traverse 的三维点云与定位平移使用米，代入前先将 `x_L、y_L` 乘以 1000。
这里只做平面位置与 yaw 的转换，不是完整六自由度三维外参。

**平移示例：** `txMm=1000, tyMm=2000, yawRad=0` 表示 O_L 在 M 下为
`(1000, 2000) mm`，两坐标系轴方向一致。机器人在 L 下的位置是 `(3, 4) m`，
转换后在 M 下是 `(4000, 6000) mm`，朝向不变。

**含旋转示例：** `txMm=1000, tyMm=2000, yawRad=π/2`（JSON 中填写数值
`1.5707963267948966`），表示 L 的 +X 轴沿 M 的 +Y 方向。机器人在 L 下为
`(1, 0) m`、朝向 `0 rad`，转换后在 M 下为 `(1000, 3000) mm`、朝向 `π/2 rad`。

**反向使用：** 若把二维导航目标转换到三维定位坐标系，必须使用逆变换：

```text
p_L = R(yawRad)^T * (p_M - [txMm, tyMm])
theta_L = normalize(theta_M - yawRad)
```

上述反算位置仍为毫米，若交给使用米的接口，需要再除以 1000。
有旋转时不能仅把 txMm、tyMm 取负作为逆变换的平移。

只有确认 L 与 M 的原点及轴方向一致时才填写全零。
有导航地图对齐/编辑结果时保存实际变换，不能始终写零；仅修改地图内容、不改变坐标对应关系时，
无需修改该变换。

路径相对 `project.json`，使用 `/`，不可写车辆绝对路径或 `..` 穿越。
角色和路径不能重复；归档只收入口声明的文件及分块索引引用的文件。
应用自有信息放应用资产记录，不能随意向严格 schema 增加字段。

## 4. 引擎原始导出如何转换为工程

本次实际 `ExportResult` 返回以下文件，所有 `entry_type` 均为 `ARTIFACT_ENTRY_TYPE_FILE`：

| 原始 relative_path | RPC role | 工程处理 |
| --- | --- | --- |
| `results/global.pcd` | LOCALIZATION_MAP_3D | 复制为 global.pcd，role=localization-map-3d，kind=point-cloud |
| `results/navigation_map_2d/map_2d.json` | NAVIGATION_MAP_2D | 复制为 map_2d.json，role=navigation-map-2d，kind=localization-map-2d |
| `results/navigation_map_2d/occupancy.json` | NAVIGATION_MAP_2D | 栅格辅助产物，不代替 map_2d.json；最小工程不收录 |
| `results/navigation_map_2d/occupancy.pgm` | NAVIGATION_MAP_2D | 同上，不加入最小工程 |
| `results/navigation_map_2d/projection_profile.json` | NAVIGATION_MAP_2D_SUPPORT | 投影辅助产物，不加入最小工程 |
| `results/mapping_state.mcap` | ENGINE_STATE | 完整工程复制为 mapping_state.mcap，role=engine-state，kind=engine-state |

表中 RPC role 省略共同前缀 `ARTIFACT_ROLE_`。按 **role 和文件名共同选择**：
NAVIGATION_MAP_2D 有三个产物，不能取第一个，也不能为每个产物生成同名角色。

RPC `representation` 与工程 `kind` 不是同一套值。例如原始状态产物为：

```json
{
  "relative_path": "results/mapping_state.mcap",
  "representation": "map-project",
  "role": "ARTIFACT_ROLE_ENGINE_STATE",
  "media_type": "application/mcap",
  "entry_type": "ARTIFACT_ENTRY_TYPE_FILE"
}
```

这里的 `map-project` 是协议分类字符串，**不表示存在 `map_project/` 目录**。
对应工程项必须是 `engine-state / engine-state / mapping_state.mcap`。
不要用旧的递归目录复制分支处理该产物。

`relative_path` 相对服务启动参数 **`--workspace`**。例如 workspace 为 `/tmp/job-A`，
上面的状态实际为 `/tmp/job-A/results/mapping_state.mcap`，不能再拼一次 results。
远程客户端需要自行传输文件，RPC 清单本身不含文件内容。
`size_bytes` 是文件大小；protobuf JSON 中 uint64 可能以字符串表达。
旧的 `sha256` 字段可能为空，本次清单未提供，不把它作为判断新格式的条件。

二维地图和 PCD 使用引擎导出的原始内容，不要重新编码为旧格式。对导航地图做编辑时，
按当前二维地图模型保存，不能将编辑后的二维地图伪装成建图状态。

## 5. 从 MCAP 取得地图身份

用 MCAP 库读取容器，检查 Header.profile 为 `traverse.mapping-state.v1`。
第一个状态消息在 `/state/records` 通道，内容为 JSON：

```json
{
  "kind": "object",
  "section": "metadata.json",
  "value": {
    "format_version": 13,
    "map_id": "151-profile-validation",
    "version": 1,
    "coordinate_frame": "map"
  }
}
```

上例只展示所需字段，实际 value 还包含其他原生元数据。
将四个字段和可选 `georeference` 提取到 `project.json.localization`。
`metadata.json` 是容器内逻辑记录名，不是工程目录下要新增的文件。
不能对二进制 MCAP 做字符串搜索来提取字段，也不能把完整 metadata 对象直接塞进 localization。

RoboSpace 可参考实现：
`backend/src/mapping/infrastructure/storage/traverseStateMetadata.ts` 的 `readTraverseStateMetadata`。
它支持读取身份或完整检查（包括完成记录、计数和必须的 section）。
车端已有完整状态检查工具：

```bash
/usr/local/urobot/lib/traverse-engine-2.8.2/bin/traverse_map_validate /path/to/mapping_state.mcap
/usr/local/urobot/lib/traverse-engine-2.8.2/bin/traverse_map_inspect /path/to/mapping_state.mcap
```

扩建读取明确指定的父 MCAP，输出新的完整 MCAP。子状态是独立完整快照，不是依赖父目录的差分包；
不能覆盖父状态。运行地图不需要重复携带状态中的关键帧，MCAP 内也不重复保存全局 PCD。

## 6. EasyFork 最小接入流程

1. 使用匹配的 proto 调用 GetServerInfo，确认协议和 build_id。
2. ValidateSession、CreateSession，配置与外参按现有传感器链路提供。
3. AddSensorDataBatch 输入传感器数据，按协议维护全局数据序号和批次序号。
4. FinishSession，RunFinalOptimization，ExportResult；确认各步骤成功后处理清单。
5. 根据第 4 节选文件，复制到临时工程目录；完整工程保留 MCAP，运行地图不包含它。
6. 从输出状态读取真实 localization 元数据，生成 schema 2 project.json。
7. 检查文件完整、状态有效、工程可以加载，再原子发布工程/ZIP；最后释放会话及临时目录。

不要新增旧格式兼容分支；应用的历史工程迁移是独立任务。
保持当前传感器数据、SI 单位及 URDF 外参解析逻辑，此次格式适配不需要更改机器人外参。

## 7. 151 路径与定位部署

| 用途 | 车端路径 |
| --- | --- |
| 建图服务入口 | `/usr/local/urobot/bin/traverse_engine_server_node` |
| proto | `/usr/local/urobot/lib/traverse-engine-2.8.2/share/traverse/proto/traverse/engine/v1/traverse_engine.proto` |
| 建图配置 | `/usr/local/urobot/params/jarvis/mapping/mapping_profile.json` |
| 定位总配置 | `/usr/local/urobot/params/jarvis/localization/localization.json` |
| 定位 profile | `/usr/local/urobot/params/jarvis/localization/3d/traverse.json` |
| 当前配置的 project_file | `/usr/local/urobot/maps/traverse/current/project.json` |

`localization3d.path_params.project_file` 可以指向 schema 2 工程入口，也可以指向普通 JSON 选择索引。
本次测试未向上面的生产路径发布地图，`localization3d.enable` 仍为 false。
生产路径中的 current 是部署目录名，不代表恢复旧引擎的版本目录结构。

若采用与 RoboSpace 一致的索引布局：

```text
projects/
  map.json
  <asset-id>/
    project.json
    map_2d.json
    global.pcd
```

`projects/map.json` 内容：

```json
{"name":"<asset-id>/project.json"}
```

此时 project_file 配置到该 map.json。name 相对索引所在目录，不使用绝对路径、父目录跳转或嵌套索引。
先完整发布运行地图，再原子更新选择索引，不能先指向尚未写完的工程。
实际生产启用定位和地图选择不属于本次测试。

## 8. 验收结果与可交付样例

2026-12-04 在 151 上直接启动**已安装入口**，独立临时 workspace，订阅现有传感器约 10 秒：

| 检查 | 结果 |
| --- | --- |
| ValidateSession、创建/删除会话 | 通过 |
| 输入数据 | 100 帧 LiDAR、2002 条 IMU |
| Finish / 最终优化 / ExportResult | 通过 |
| 原始产物 | 6 个普通文件，大小与清单一致 |
| 旧 map_project 目录 | 未生成 |
| MCAP 完整状态重载 | 通过，map_id=151-profile-validation，version=1，1 个节点、4588 个关键帧点 |
| 工程 localization 与 MCAP 元数据 | 一致 |
| 不含 MCAP 的运行地图读取 | 原生读取测试 13/13 通过 |
| 含 MCAP 的完整工程读取 | 原生读取测试 13/13 通过 |

两个 13/13 是同一套读取测试分别使用运行地图和完整工程执行，不能理解为新增 26 个不同用例。
此前配套升级已通过 ARM64 53 项 CTest、ROS1 256 个独立用例，以及分块运行地图和隔离 ROS1 地图加载验证；
详见 [151 升级记录](TRAVERSE_SCHEMA2_151_20261204.md)。

车端测试目录：`/home/ucore/traverse-format-check-20261204/`，包含：

- `runtime-map.zip`：可读取的 schema 2 运行地图样例。
- `full-project.zip`：包含 MCAP 的完整工程样例。
- `export-manifest.json`：本轮实际 RPC 返回清单。
- `rpc-export-report.json`、`format-report.json`、`logs/`：测试证据。
- `test-format.py`、`package-format.py`：本轮测试脚本。

样例用于格式联调，来自短时间采样，**不作为生产导航地图**。
本次验证的是安装引擎输出、状态完整性和定位读取合同；没有运行 EasyFork 保存/导入流程，
没有验证大范围地图精度、实际导航或扩建效果。

EasyFork 完成适配后，验收其导出 ZIP 根目录、schema、身份字段、产物映射，再验证完整工程能重新加载，
以及删除 MCAP 并移除对应 representation 后运行地图仍能定位加载。

## 9. 实现依据

- Traverse main：`32c37c6a3cad50d8fb5f06ce57073f658f9c8049`；安装二进制编译源 `baa336c9465221b6e265d4cb7e3583d8b02a5b3f`，后续仅测试/文档变化。
- RoboSpace：`8177f93bc`，`docs/architecture/map-project.md`、`docs/design/map-engineering-format.md`。
- RPC 产物映射：RoboSpace `backend/src/mapping/infrastructure/traverse/managedTraverseRuntime.ts` 的 `artifactMapping`。
- 状态身份读取：RoboSpace `backend/src/mapping/infrastructure/storage/traverseStateMetadata.ts`。

本说明不要求复制 RoboSpace 的资产管理实现；EasyFork 只需实现上述文件合同和当前所需的保存/部署流程。
