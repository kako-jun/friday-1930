---
engine: name-name
chapter: 1
title: "Friday 19:30 — DQ風テストタウン"
raycast_palette: gb
dialog_style: dq
---

## dq-data: マスター

[パーティ hero]
名前: ゆうしゃ
レベル: 1
HP: 20
MP: 4
ATK: 5
DEF: 3
AGI: 4
[/パーティ]

[モンスター slime]
名前: スライム
HP: 10
ATK: 3
DEF: 1
AGI: 2
EXP: 2
GOLD: 1
[/モンスター]

[モンスター ghost]
名前: ゴースト
HP: 14
ATK: 5
DEF: 2
AGI: 6
EXP: 4
GOLD: 3
[/モンスター]

## dq-town: テストタウン [view=raycast]

[マップ 20x16 タイル=32]
TTTTTTTTTTTTTTTTTTTT
T..................T
T.WWT..............T
TTWWT..............T
T..TTTTT.RR........T
T..T.....RR........T
T..TTTTT.RR........T
TRRRRRRRRWWRRRRRRRRT
TRRRRRRRRWWRRRRRRRRT
T........RR........T
T........RR.TT.TT..T
T........RR.T...T..T
T........RR.TTTTT..T
T........RR........T
T........RR........T
TTTTTTTTTRRTTTTTTTTT
[/マップ]

[エンカウント率: 0]

[プレイヤー @9,14 向き=上]

[NPC 宿屋の主人 @4,5 色=#ff9999]
やあ、旅の方。
うちの宿は 一泊 8ゴールドだよ。
[/NPC]

[NPC 神父 @11,6 色=#ffffff scene=dq_priest_talk]
教会はいつでも開いておるよ。
[/NPC]

[NPC 村人 @5,7 色=#99ff99]
この町は のどかでいいところだよ。
井戸のそばを通ると なんだか清々しいんだ。
[/NPC]

[イベント dq_well]
井戸の水は ひんやりと澄んでいる。
旅の無事を祈って 一口飲んだ。
[/イベント]

[トリガー @11,7 scene=dq_well]

[イベント dq_priest_talk]
よくぞ参られた。
この町の井戸は 古くから旅人を見守っておる。
どうか ご無事で。
[/イベント]
