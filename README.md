[README.md](https://github.com/user-attachments/files/36138713/README.md)
-游戏内输入"/tpa"查看完整提示

-给世界加上家、公共传送点、玩家互传和返回，所有玩家都能用

![命令说明](传送管理说明.png)

-命令：

 /sethome [名字]     设置家（默认 home；访客 1 个、成员 5 个、操作员不限）

 /home [名字]       回到自己的家

 /delhome 名字      删除一个家

 /homes          列出自己的家



 /setwarp 名字      设置公共传送点（需要操作员）

 /warp 名字        传送到公共传送点（所有人可用）

 /delwarp 名字      删除公共传送点（需要操作员）

 /warps          列出公共传送点



 /tpa 玩家        请求传送到对方

 /tpahere 玩家      请求对方传送到你这里

 /tpaccept        接受传送请求

 /tpdeny         拒绝传送请求

 /tpcancel        取消自己发出的请求



 /back          回到上一次传送前的位置，或上次死亡的位置



 /tpa remove_all      清空全部传送数据，连存档里的记录键一起删（操作员）



-说明：

-这个模组对普通玩家开放：家、传送点、互传、返回，访客和成员都能用。只有 /setwarp、/delwarp、/tpa remove_all 三处需要操作员（就当是"谁能动公共设施"的区别）。

-数据只保存在当前世界存档里，不联网、不上传。

-房主客户端另外写一份明文 tpa.txt。它不在存档文件夹里（存档文件夹里只有 db、level.dat、behavior_packs、resource_packs），在游戏目录的 storge 下面：

 Windows：C:\Users\你的用户名\AppData\Roaming\MinecraftPC_Netease_PB\storge\stream\users\你的网易uid\你的存档id\config\tpa.txt

 安卓：/storage/emulated/0/Android/data/com.netease.x19/files/storge/stream/users/你的网易uid/你的存档id/config/tpa.txt

-「你的存档id」就是 minecraftWorlds 下那个文件夹名，「你的网易uid」就是 users 下那个数字文件夹。这份明文删掉不影响游戏内数据，下次改动会重新生成。

-文件分两段：上面是「当前」——现在有哪些家、哪些公共传送点、各自坐标；下面是「操作记录」，只往后加，谁在什么时候设了/删了哪个家或传送点，一行一条，最多留最近 500 条。

-/tpa remove_all 清空数据时，只有「当前」那一段变空，操作记录不会被清掉，文件里反而会多一条「某时某人清空了 N 个家、M 个传送点」。

-传送冷却 3 秒，互传请求 60 秒过期。

-家的数量按身份分档：访客 1 个、成员 5 个、操作员不限。

-管理员身份只认游戏自带的权限等级，不需要安装其他模组。
