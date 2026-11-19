# -*- coding: utf-8 -*-

from common.mod import Mod
import mod.server.extraServerApi as serverApi


@Mod.Binding(name="NeteaseMod_Teleport", version="1.0.0")
class NeteaseMod_Teleport(object):

    def __init__(self):
        pass

    @Mod.InitServer()
    def ServerInit(self):
        serverApi.RegisterSystem(
            "TeleportMod",
            "TeleportSystem",
            "Script_NeteaseMod_Teleport.teleportSystem.TeleportSystem"
        )

    @Mod.DestroyServer()
    def ServerDestroy(self):
        pass
