# -*- coding: utf-8 -*-
"""
传送系统（独立行为包）

命令：
    /tpa <玩家>         请求传送到对方
    /tpahere <玩家>     请求对方传送到你这里
    /tpaccept [玩家]    接受请求
    /tpdeny [玩家]      拒绝请求
    /tpcancel           取消自己发出的请求
    /sethome [名字]     设置家（默认 home）
    /home [名字]        回家
    /delhome <名字>     删除家
    /homes              列出自己的家
    /setwarp <名字>     设置公共传送点（管理员）
    /warp <名字>        去公共传送点
    /delwarp <名字>     删除公共传送点（管理员）
    /warps              列出公共传送点
    /back               回到上次传送或死亡的位置

设计与解耦：
    * 不与任何其他模组交互：管理员判定只取原版操作员等级 GetPlayerOperation()。
    * 不调用权限包的接口，权限包装不装都能跑。
    * 数据只存在当前世界存档的自定义数据里，不联网。

兼容性要点（踩过的坑，别改回去）：
    1. OnScriptTickServer 不传参数，所以 OnTick 只接收 self。
    2. 自定义命令的 str 参数不吃纯数字，所以每个带名字的命令都配了 args1 变体，
       用 int 接住纯数字名字；取值时不要按类型过滤，统一转文本。
    3. NotifyOneMessage 必须收 UTF-8 字节，传 unicode 中文会静默丢弃。
       仍失败时走 /tellraw 兜底，避免"敲了命令毫无反应"。
    4. 跨维度传送的坐标语义与脚部坐标可能差一个身高，切换后延迟再校正一次。
    5. PlayerDieEvent 触发时可能已经读不到坐标，所以每秒采样一次位置做保险。
    6. 世界自定义数据不接受嵌套 dict，统一 json.dumps 成字符串。
"""

import json

import mod.server.extraServerApi as serverApi

ServerSystem = serverApi.GetServerSystemCls()

DATA_KEY = "teleport_data_v1"

TP_TIMEOUT_TICKS = 1200       # 传送请求 60 秒过期
COOLDOWN_TICKS = 60           # 传送冷却 3 秒
MAX_NAME_LEN = 16             # 名字最长
SAMPLE_INTERVAL = 20          # 每 20 tick（约 1 秒）采样一次在线玩家位置
DIM_FIX_DELAY = 2             # 跨维度后延迟多少 tick 校正脚部坐标
SAVE_INTERVAL = 100           # 脏数据最多攒 5 秒再落盘

# 家的数量上限，按原版操作员等级分档（-1 = 不限）。
# 对照 EssentialsX 的 sethome-multiple 配置表：
#   EssentialsX              本模组
#   default: 3          ->   访客 0
#   vip: 5              ->   成员 1
#   essentials...unlimited -> 操作员 2
# EssentialsX 靠权限节点决定玩家属于哪一档；这里没有权限插件，
# 直接用游戏自带的权限等级 GetPlayerOperation() 当档位。
HOME_LIMITS = {
    0: 1,      # 访客
    1: 5,      # 成员
    2: -1,     # 操作员：-1 表示不限
}

DEBUG = True                  # 上架前改 False

try:
    text_type = unicode
except NameError:
    text_type = str

# GetPlayerUid 在单机/测试世界会返回占位值，这些都不是真 uid
INVALID_UIDS = (u"0", u"-1", u"4294967295", u"None")

COLOR = u"§b"


def _to_text(value):
    """统一转成 unicode 文本，避免 Python2 下 str/unicode 混用。"""
    if value is None:
        return None
    if isinstance(value, text_type):
        return value
    if isinstance(value, str):
        try:
            return value.decode("utf-8")
        except Exception:
            return value.decode("utf-8", "replace")
    try:
        return text_type(value)
    except Exception:
        return None


def _as_dest(value):
    """把 [x, y, z, dim] 规范成四个数字，不合法返回 None。"""
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        return [float(value[0]), float(value[1]), float(value[2]), int(value[3])]
    except Exception:
        return None


class TeleportSystem(ServerSystem):

    def __init__(self, namespace, system_name):
        super(TeleportSystem, self).__init__(namespace, system_name)
        engine_ns = serverApi.GetEngineNamespace()
        engine_sys = serverApi.GetEngineSystemName()

        self.ListenForEvent(engine_ns, engine_sys,
                            "CustomCommandTriggerServerEvent", self, self.OnCommand)
        self.ListenForEvent(engine_ns, engine_sys,
                            "OnScriptTickServer", self, self.OnTick)
        self.ListenForEvent(engine_ns, engine_sys,
                            "PlayerDieEvent", self, self.OnPlayerDie)
        self.ListenForEvent(engine_ns, engine_sys,
                            "DelServerPlayerEvent", self, self.OnPlayerLeave)

        self._homes = {}          # {identity: {name: [x,y,z,dim]}}
        self._warps = {}          # {name: [x,y,z,dim]}
        self._back = {}           # {identity: [x,y,z,dim]}
        self._requests = []       # [{from, to, type, due}]
        self._cooldown = {}       # {playerId: tick}
        self._last_pos = {}       # {playerId: [x,y,z,dim]}  每秒采样
        self._pending_pos = {}    # {playerId: {pos, due}}    跨维度后校正
        self._tick = 0
        self._dirty = False

        self._load()
        self._log(u"loaded homes=%d warps=%d back=%d"
                  % (len(self._homes), len(self._warps), len(self._back)))

    # ------------------------------------------------------------------ 基础

    def _level_id(self):
        return serverApi.GetLevelId()

    def _extra(self):
        return serverApi.GetEngineCompFactory().CreateExtraData(self._level_id())

    def _log(self, msg):
        if not DEBUG:
            return
        try:
            print(b"[tp] " + _to_text(msg).encode("utf-8"))
        except Exception:
            pass

    def _reply(self, player_id, msg):
        """发一条系统消息。先走 NotifyOneMessage，不行再用 /tellraw 兜底。"""
        text = _to_text(msg) or u""
        try:
            comp = serverApi.GetEngineCompFactory().CreateMsg(self._level_id())
            comp.NotifyOneMessage(player_id, text.encode("utf-8"),
                                  COLOR.encode("utf-8"))
            self._log(u"reply[notify] -> %s" % player_id)
            return
        except Exception as exc:
            self._log(u"reply[notify] failed: %s" % exc)

        try:
            safe = text.replace(u"\\", u"\\\\").replace(u'"', u'\\"')
            cmd = (u'/tellraw @s {"rawtext":[{"text":"%s"}]}' % safe).encode("utf-8")
            serverApi.GetEngineCompFactory().CreateCommand(
                self._level_id()).SetCommand(cmd, player_id)
            self._log(u"reply[tellraw] -> %s" % player_id)
        except Exception as exc:
            self._log(u"reply[tellraw] failed: %s" % exc)

    def _name(self, player_id):
        try:
            name = serverApi.GetEngineCompFactory().CreateName(player_id).GetName()
        except Exception:
            return None
        return _to_text(name) if name else None

    def _online_ids(self):
        try:
            ids = serverApi.GetPlayerList()
        except Exception:
            return []
        if not isinstance(ids, (list, tuple)):
            return []
        return [pid for pid in ids if isinstance(pid, (str, text_type))]

    def _is_online(self, player_id):
        return player_id in self._online_ids()

    def identity(self, player_id):
        """玩家身份：uid 优先，拿不到真 uid 就退回名字。

        GetPlayerUid 在单人/测试世界会返回占位值（4294967295 / -1 / 0）。
        这种值绝不能当身份用——否则所有玩家会挤在同一个 key 上，家全部串在一起。
        退而用名字做身份：多人时至少每个人是分开的，代价是改名后会认不出旧家。
        """
        uid = None
        try:
            comp = serverApi.GetEngineCompFactory().CreateHttp(self._level_id())
            uid = comp.GetPlayerUid(player_id)
        except Exception:
            uid = None
        s = _to_text(uid) if uid is not None else u""
        if s and s not in INVALID_UIDS:
            return u"uid:" + s

        name = self._name(player_id)
        if name:
            return u"name:" + name
        return u"local"

    def _is_admin(self, player_id):
        """只认原版操作员等级，不与任何其他模组交互。"""
        try:
            comp = serverApi.GetEngineCompFactory().CreatePlayer(player_id)
            return comp.GetPlayerOperation() >= 2
        except Exception:
            return False

    # ------------------------------------------------------------------ 位置

    def _pos(self, player_id):
        try:
            pos = serverApi.GetEngineCompFactory().CreatePos(player_id).GetFootPos()
            dim = serverApi.GetEngineCompFactory().CreateDimension(
                player_id).GetEntityDimensionId()
            return [float(pos[0]), float(pos[1]), float(pos[2]), int(dim)]
        except Exception as exc:
            self._log(u"pos failed [%s]: %s" % (player_id, exc))
            return None

    def _teleport(self, player_id, dest):
        dest = _as_dest(dest)
        if dest is None:
            return False
        x, y, z, dim = dest
        try:
            dim_comp = serverApi.GetEngineCompFactory().CreateDimension(player_id)
            current = int(dim_comp.GetEntityDimensionId())
            if current != int(dim):
                dim_comp.ChangePlayerDimension(int(dim), (x, y, z))
                # 换维度时引擎对 pos 的取法可能算到头部，稍后再对齐一次脚部
                self._pending_pos[player_id] = {
                    "pos": (x, y, z),
                    "due": self._tick + DIM_FIX_DELAY,
                }
            else:
                serverApi.GetEngineCompFactory().CreatePos(
                    player_id).SetFootPos((x, y, z))
            return True
        except Exception as exc:
            self._log(u"teleport failed: %s" % exc)
            return False

    def _remember_back(self, player_id):
        pos = self._pos(player_id)
        if pos:
            self._back[self.identity(player_id)] = pos
            self._dirty = True
        return pos

    def _check_cooldown(self, player_id):
        last = self._cooldown.get(player_id, -999999)
        if self._tick - last < COOLDOWN_TICKS:
            left = (COOLDOWN_TICKS - (self._tick - last)) / 20.0
            self._reply(player_id, u"[传送] 冷却中，请 %.1f 秒后再试。" % left)
            return False
        self._cooldown[player_id] = self._tick
        return True

    # ------------------------------------------------------------------ 存储

    def _load(self):
        raw = None
        try:
            raw = self._extra().GetExtraData(DATA_KEY)
        except Exception as exc:
            self._log(u"load failed: %s" % exc)

        data = None
        if isinstance(raw, (str, text_type)):
            try:
                data = json.loads(_to_text(raw))
            except Exception as exc:
                self._log(u"json failed: %s" % exc)
        elif isinstance(raw, dict):
            data = raw

        if not isinstance(data, dict):
            return

        homes = data.get("homes")
        if isinstance(homes, dict):
            for ident, points in homes.items():
                if not isinstance(points, dict):
                    continue
                clean = {}
                for name, dest in points.items():
                    dest = _as_dest(dest)
                    if dest is not None:
                        clean[_to_text(name)] = dest
                if clean:
                    self._homes[_to_text(ident)] = clean

        warps = data.get("warps")
        if isinstance(warps, dict):
            for name, dest in warps.items():
                dest = _as_dest(dest)
                if dest is not None:
                    self._warps[_to_text(name)] = dest

        back = data.get("back")
        if isinstance(back, dict):
            for ident, dest in back.items():
                dest = _as_dest(dest)
                if dest is not None:
                    self._back[_to_text(ident)] = dest

    def _save(self):
        try:
            payload = json.dumps({
                "homes": self._homes,
                "warps": self._warps,
                "back": self._back,
            })
            comp = self._extra()
            comp.SetExtraData(DATA_KEY, payload)
            comp.SaveExtraData()
            self._dirty = False
            self._log(u"save ok homes=%d warps=%d back=%d"
                      % (len(self._homes), len(self._warps), len(self._back)))
            return True
        except Exception as exc:
            self._log(u"save failed: %s" % exc)
            return False

    def _touch(self):
        """标记有改动，由 tick 攒批落盘。"""
        self._dirty = True

    # ------------------------------------------------------------------ 命令入口

    def OnCommand(self, args):
        name = args.get("command")
        origin = args.get("origin") or {}
        player_id = origin.get("entityId")
        if not name or not player_id:
            return

        handler = getattr(self, "_cmd_" + name, None)
        if handler is None:
            return

        raw = []
        for item in (args.get("args") or []):
            raw.append(item.get("value") if isinstance(item, dict) else item)
        first = raw[0] if raw else None

        self._log(u"cmd=%s raw=%s" % (name, raw))

        if name in ("tpa", "tpahere"):
            # 目标可能是实体选择器（list）也可能是名字（str），原样传
            handler(player_id, first)
            return

        # 其余命令只吃一个名字：不按类型过滤，int 变体也能转成文本
        text = _to_text(first)
        handler(player_id, text.strip() if text else u"")

    # ------------------------------------------------------------------ 家

    def _cmd_sethome(self, player_id, name):
        name = name or u"home"
        if len(name) > MAX_NAME_LEN:
            self._reply(player_id, u"[传送] 名字太长（最多 %d 字）。" % MAX_NAME_LEN)
            return
        pos = self._pos(player_id)
        if not pos:
            self._reply(player_id, u"[传送] 读取坐标失败，请稍后再试。")
            return

        ident = self.identity(player_id)
        homes = self._homes.setdefault(ident, {})
        existed = name in homes
        limit = self._home_limit(player_id)
        if not existed and limit >= 0 and len(homes) >= limit:
            self._reply(player_id, u"[传送] 家的数量已达上限（%d 个），先 /delhome 删一个。"
                        % limit)
            return

        homes[name] = pos
        self._touch()
        self._save()
        if existed:
            self._reply(player_id, u"[传送] 已更新家：%s" % name)
        else:
            self._reply(player_id, u"[传送] 已设置家：%s" % name)

    def _cmd_home(self, player_id, name):
        name = name or u"home"
        dest = (self._homes.get(self.identity(player_id)) or {}).get(name)
        if not dest:
            self._reply(player_id, u"[传送] 没有这个家：%s，用 /homes 查看。" % name)
            return
        if not self._check_cooldown(player_id):
            return
        self._remember_back(player_id)
        if self._teleport(player_id, dest):
            self._reply(player_id, u"[传送] 已传送到家：%s" % name)

    def _cmd_delhome(self, player_id, name):
        if not name:
            self._reply(player_id, u"[传送] 用法：/delhome <名字>，用 /homes 查看现有名字。")
            return
        homes = self._homes.get(self.identity(player_id)) or {}
        if name not in homes:
            self._reply(player_id, u"[传送] 没有这个家：%s" % name)
            return
        del homes[name]
        self._touch()
        self._save()
        self._reply(player_id, u"[传送] 已删除家：%s" % name)

    def _reply_list(self, player_id, title, names):
        """一条一个，方便看。

        单条消息塞一长串名字会被引擎截断，那正是"传送点多了就显示不全"的原因。
        """
        self._reply(player_id, u"[传送] %s（共 %d 个）：" % (title, len(names)))
        for i, name in enumerate(names):
            self._reply(player_id, u"  %d. %s" % (i + 1, name))

    def _home_limit(self, player_id):
        """当前玩家能设几个家；-1 表示不限。

        对照 EssentialsX：靠权限节点取档位，这里用原版权限等级取档位。
        """
        level = 0
        try:
            level = int(serverApi.GetEngineCompFactory().CreatePlayer(
                player_id).GetPlayerOperation())
        except Exception:
            level = 0
        return HOME_LIMITS.get(level, HOME_LIMITS[0])

    def _cmd_homes(self, player_id, _text):
        homes = self._homes.get(self.identity(player_id)) or {}
        if not homes:
            self._reply(player_id, u"[传送] 你还没有设置家，用 /sethome 设置。")
            return
        self._reply_list(player_id, u"你的家", sorted(homes.keys()))

    # ------------------------------------------------------------------ 公共传送点

    def _cmd_setwarp(self, player_id, name):
        if not name:
            self._reply(player_id, u"[传送] 用法：/setwarp <名字>")
            return
        if not self._is_admin(player_id):
            self._reply(player_id, u"[传送] 只有操作员可以设置公共传送点。")
            return
        if len(name) > MAX_NAME_LEN:
            self._reply(player_id, u"[传送] 名字太长（最多 %d 字）。" % MAX_NAME_LEN)
            return
        pos = self._pos(player_id)
        if not pos:
            self._reply(player_id, u"[传送] 读取坐标失败，请稍后再试。")
            return
        existed = name in self._warps
        self._warps[name] = pos
        self._touch()
        self._save()
        if existed:
            self._reply(player_id, u"[传送] 已更新公共传送点：%s" % name)
        else:
            self._reply(player_id, u"[传送] 已设置公共传送点：%s" % name)

    def _cmd_warp(self, player_id, name):
        if not name:
            self._reply(player_id, u"[传送] 用法：/warp <名字>，用 /warps 查看全部。")
            return
        dest = self._warps.get(name)
        if not dest:
            self._reply(player_id, u"[传送] 没有这个传送点：%s，用 /warps 查看全部。" % name)
            return
        if not self._check_cooldown(player_id):
            return
        self._remember_back(player_id)
        if self._teleport(player_id, dest):
            self._reply(player_id, u"[传送] 已传送到：%s" % name)

    def _cmd_delwarp(self, player_id, name):
        if not name:
            self._reply(player_id, u"[传送] 用法：/delwarp <名字>")
            return
        if not self._is_admin(player_id):
            self._reply(player_id, u"[传送] 只有操作员可以删除公共传送点。")
            return
        if name not in self._warps:
            self._reply(player_id, u"[传送] 没有这个传送点：%s" % name)
            return
        del self._warps[name]
        self._touch()
        self._save()
        self._reply(player_id, u"[传送] 已删除传送点：%s" % name)

    def _cmd_warps(self, player_id, _text):
        if not self._warps:
            self._reply(player_id, u"[传送] 还没有公共传送点，操作员可以用 /setwarp 设置。")
            return
        self._reply_list(player_id, u"公共传送点", sorted(self._warps.keys()))

    # ------------------------------------------------------------------ 玩家互传

    def _pick_target(self, player_id, value):
        """目标可能是实体选择器返回的 list，也可能是名字/uid 文本。"""
        if isinstance(value, (list, tuple)):
            for item in value:
                item = _to_text(item)
                if item and item != player_id:
                    return item
            return None

        text = _to_text(value)
        if not text:
            return None
        text = text.strip()
        if not text:
            return None

        # 先按名字找，再按 uid 找
        found = self._find_by_name(text)
        if found:
            return found
        return self._find_by_uid(text)

    def _cmd_tpa(self, player_id, value):
        self._request(player_id, value, False)

    def _cmd_tpahere(self, player_id, value):
        self._request(player_id, value, True)

    def _request(self, player_id, value, here):
        target = self._pick_target(player_id, value)
        if not target:
            self._reply(player_id, u"[传送] 找不到这个在线玩家。")
            return
        if target == player_id:
            self._reply(player_id, u"[传送] 不能对自己发传送请求。")
            return
        if not self._check_cooldown(player_id):
            return

        # 同一对玩家、同一方向只保留一条
        self._requests = [r for r in self._requests
                          if not (r["from"] == player_id and r["to"] == target)]
        self._requests.append({
            "from": player_id,
            "to": target,
            "type": "tpahere" if here else "tpa",
            "due": self._tick + TP_TIMEOUT_TICKS,
        })

        target_name = self._name(target) or u"对方"
        my_name = self._name(player_id) or u"玩家"

        if here:
            self._reply(player_id, u"[传送] 已请求 %s 传送到你这里。" % target_name)
        else:
            self._reply(player_id, u"[传送] 已请求传送到 %s。" % target_name)
        self._reply(target, u"[传送] %s %s，输入 /tpaccept 接受，/tpdeny 拒绝。（60 秒内有效）"
                    % (my_name, u"请求传送到你这里" if here else u"请求传送到你那里"))
        self._log(u"request %s -> %s (%s)"
                  % (player_id, target, "tpahere" if here else "tpa"))

    def _find_request(self, player_id, name=None):
        for req in self._requests:
            if req["to"] != player_id:
                continue
            if name and self._name(req["from"]) != name:
                continue
            return req
        return None

    def _cmd_tpaccept(self, player_id, name):
        req = self._find_request(player_id, name or None)
        if not req:
            self._reply(player_id, u"[传送] 没有等待你接受的请求。")
            return
        self._requests.remove(req)

        if req["type"] == "tpa":
            mover, dest_owner = req["from"], req["to"]
        else:
            mover, dest_owner = req["to"], req["from"]

        if not self._is_online(mover):
            self._reply(player_id, u"[传送] 对方已离线，请求作废。")
            return

        dest = self._pos(dest_owner)
        if not dest:
            self._reply(player_id, u"[传送] 读取坐标失败，请稍后再试。")
            return

        self._remember_back(mover)
        if self._teleport(mover, dest):
            self._reply(mover, u"[传送] 请求已接受，已传送。")
            self._reply(dest_owner, u"[传送] 已接受，%s 已传送到你这里。"
                        % (self._name(mover) or u"对方"))

    def _cmd_tpdeny(self, player_id, name):
        req = self._find_request(player_id, name or None)
        if not req:
            self._reply(player_id, u"[传送] 没有等待你处理的请求。")
            return
        self._requests.remove(req)
        self._reply(player_id, u"[传送] 已拒绝传送请求。")
        self._reply(req["from"], u"[传送] 对方拒绝了你的传送请求。")

    def _cmd_tpcancel(self, player_id, _text):
        before = len(self._requests)
        self._requests = [r for r in self._requests if r["from"] != player_id]
        if len(self._requests) == before:
            self._reply(player_id, u"[传送] 你没有发出待处理的请求。")
        else:
            self._reply(player_id, u"[传送] 已取消发出的请求。")

    # ------------------------------------------------------------------ 返回

    def _cmd_back(self, player_id, _text):
        dest = self._back.get(self.identity(player_id))
        if not dest:
            self._reply(player_id, u"[传送] 没有可返回的位置。")
            return
        if not self._check_cooldown(player_id):
            return

        # 先记下当前位置，这样再敲一次 /back 能跳回来
        here = self._pos(player_id)
        if self._teleport(player_id, dest):
            if here:
                self._back[self.identity(player_id)] = here
                self._touch()
            self._reply(player_id, u"[传送] 已返回上一次的位置。")

    def OnPlayerDie(self, args):
        player_id = args.get("id")
        if not player_id:
            return
        # 死亡瞬间可能已经读不到坐标，优先用 1 秒内采样到的位置
        pos = self._last_pos.get(player_id) or self._pos(player_id)
        if pos:
            self._back[self.identity(player_id)] = pos
            self._save()
            self._log(u"death back set for %s" % player_id)

    def OnPlayerLeave(self, args):
        player_id = args.get("id")
        if not player_id:
            return

        self._cooldown.pop(player_id, None)
        self._last_pos.pop(player_id, None)
        self._pending_pos.pop(player_id, None)

        dropped = [r for r in self._requests
                   if r["from"] == player_id or r["to"] == player_id]
        if not dropped:
            return
        self._requests = [r for r in self._requests
                          if r["from"] != player_id and r["to"] != player_id]
        for req in dropped:
            other = req["to"] if req["from"] == player_id else req["from"]
            self._reply(other, u"[传送] 对方已离线，请求已取消。")

    # ------------------------------------------------------------------ 每帧

    def OnTick(self):
        self._tick += 1

        # 跨维度后补齐脚部坐标
        if self._pending_pos:
            for pid in list(self._pending_pos.keys()):
                item = self._pending_pos[pid]
                if self._tick < item["due"]:
                    continue
                try:
                    serverApi.GetEngineCompFactory().CreatePos(pid).SetFootPos(item["pos"])
                except Exception as exc:
                    self._log(u"dim fix failed [%s]: %s" % (pid, exc))
                self._pending_pos.pop(pid, None)

        # 每秒采样一次在线玩家位置，给死亡点做保险
        if self._tick % SAMPLE_INTERVAL == 0:
            for pid in self._online_ids():
                pos = self._pos(pid)
                if pos:
                    self._last_pos[pid] = pos

        # 请求过期
        if self._requests:
            remain = []
            for req in self._requests:
                if self._tick >= req["due"]:
                    self._reply(req["from"], u"[传送] 请求已过期。")
                    self._reply(req["to"], u"[传送] 一条传送请求已过期。")
                    continue
                remain.append(req)
            self._requests = remain

        # 攒批落盘，避免每帧写盘
        if self._dirty and self._tick % SAVE_INTERVAL == 0:
            self._save()

    # ------------------------------------------------------------------ 查询

    def _find_by_name(self, name):
        for pid in self._online_ids():
            if self._name(pid) == name:
                return pid
        return None

    def _find_by_uid(self, uid):
        if not uid:
            return None
        for pid in self._online_ids():
            found = None
            try:
                comp = serverApi.GetEngineCompFactory().CreateHttp(self._level_id())
                found = comp.GetPlayerUid(pid)
            except Exception:
                found = None
            if _to_text(found) == uid:
                return pid
        return None
