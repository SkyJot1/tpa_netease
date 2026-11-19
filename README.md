# 传送系统（网易我的世界 · 基岩版）

给世界加上**家、公共传送点、玩家互传、返回**，14 条命令，所有人都能用，全中文提示。

独立行为包：不依赖任何其他模组，管理员身份只认游戏自带的操作员等级。

![命令说明](传送管理说明.png)

## 功能

- **个人家**：`/sethome` 存下当前位置，`/home` 回去；可以起名字（中文、纯数字都行），`/homes` 列出来，`/delhome` 删掉
- **公共传送点**：操作员 `/setwarp 名字` 建点，所有人 `/warp 名字` 过去；`/warps` 查看，`/delwarp` 删除
- **玩家互传**：`/tpa`、`/tpahere` 发起请求，对方 `/tpaccept` 或 `/tpdeny`，发出方也能 `/tpcancel`
- **返回**：`/back` 回到上次传送前的位置，再输一次跳回来；死亡后回死亡点
- **跨维度**：家在哪个维度就回哪个维度，下界设的家从主世界 `/home` 会正确切过去

## 命令

| 命令 | 说明 |
|---|---|
| `/sethome [名字]` | 设置家（默认 `home`） |
| `/home [名字]` | 回到自己的家 |
| `/delhome 名字` | 删除一个家 |
| `/homes` | 列出自己的家 |
| `/setwarp 名字` | 设置公共传送点（需要操作员） |
| `/warp 名字` | 传送到公共传送点（所有人可用） |
| `/delwarp 名字` | 删除公共传送点（需要操作员） |
| `/warps` | 列出公共传送点 |
| `/tpa 玩家` | 请求传送到对方 |
| `/tpahere 玩家` | 请求对方传送到你这里 |
| `/tpaccept` | 接受传送请求 |
| `/tpdeny` | 拒绝传送请求 |
| `/tpcancel` | 取消自己发出的请求 |
| `/back` | 回到上一次传送前的位置，或上次死亡的位置 |

## 规则

| 项 | 值 |
|---|---|
| 传送冷却 | 3 秒 |
| 互传请求有效期 | 60 秒 |
| 名字最长 | 16 字 |
| 家的数量 | 访客 1 个 / 成员 5 个 / 操作员不限 |

名额和冷却都写在 `teleportSystem.py` 顶部的常量里，想改直接改：

```python
TP_TIMEOUT_TICKS = 1200    # 请求 60 秒过期
COOLDOWN_TICKS   = 60      # 冷却 3 秒
MAX_NAME_LEN     = 16
HOME_LIMITS      = {0: 1, 1: 5, 2: -1}   # -1 = 不限
```

## 安装

把 `behavior_pack/` 整个目录放进世界存档的 `behavior_packs/`，并在 `world_behavior_packs.json` 里登记；或者把 `behavior_pack/` 压成行为包 zip 直接传到网易开发者平台。

## 打包（提审 / 上传平台）

要的是**行为包 zip**：`pack_manifest.json` 在压缩包根目录。

```bash
cd behavior_pack
zip -r ../传送系统.zip .        # 或者全选里面的内容 → 右键压缩
```

压缩包里应该只有：

```
pack_manifest.json
netease_commands/*.json
Script_NeteaseMod_Teleport/{__init__.py, modMain.py, teleportSystem.py}
```

**不要**把外层目录或项目文件（`studio.json`、`work.mcscfg`、`resource_pack_*`）一起压进去 —— 上传后会解压成散文件，游戏里 `addon list` 为空，所有命令连提示都没有。

## 数据存在哪

全部存在世界存档的 ExtraData 里，键名 `teleport_data_v1`，跟着世界走，换机器 / 备份世界都不会丢。不联网、不上传。

## 兼容

- 网易我的世界基岩版，ModSDK（Python 2）
- `min_engine_version: 1.18.0`
- 与权限管理模组完全独立，可单独装，也可两个一起装

## 仓库结构

```
behavior_pack/                 唯一源码位置，改这里
├── pack_manifest.json         header uuid 1ff442d3-…，version 0.0.4
├── netease_commands/          14 条命令定义，每个命令一个 json
└── Script_NeteaseMod_Teleport/
    ├── __init__.py            包标记
    ├── modMain.py             RegisterSystem 注册入口
    └── teleportSystem.py      全部逻辑：家、传送点、互传、back、跨维度、冷却
传送管理说明.png                 命令说明图
封面_tpa.png                    封面
```

`studio.json` / `work.mcscfg` / `editor.name` 是 MCStudio 的工程文件（记录账号、编辑状态、工程 UID），开源发布不需要，已在 `.gitignore` 挡掉。工程文件与提审 zip 另存在本地 `TeleportPack/`，不进本仓库。

仓库里有两个隐藏文件，别漏了：

| 文件 | 作用 |
|---|---|
| `.gitignore` | 规定哪些文件不进仓库：`studio.json`、`work.mcscfg`、`editor.name`、`*.zip`、`__pycache__` |
| `.gitattributes` | 行尾统一 LF；`png` / `zip` 标成二进制 |

`.git/` 是 git 自己的目录（本地历史），由 `git init` 生成，不提交。

## 开发

- **改命令定义**：`netease_commands/*.json` 里加文件，同时在 `teleportSystem.py` 加同名 `_cmd_xxx` 方法
- **纯数字名字**：自定义命令的 `str` 参数收不到纯数字，所以每条带名字的命令都配了 `args1`（`int` 类型）接住，脚本取值时按 `args` + `args1` 合并，不按类型过滤
- **调试日志**：`teleportSystem.py` 顶部 `DEBUG = True`，发布前改成 `False`
- **只能联机验证的三件事**：uid 身份（单人返回占位值 `4294967295`）、`/tpa` 全流程、操作员判定

## 许可

本仓库暂未附许可证，作者确认后在此补充。
