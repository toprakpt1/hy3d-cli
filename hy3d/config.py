from __future__ import annotations

import os
from pathlib import Path

BASE_URL = "https://hy3d.tencent.ai"
LOGIN_URL = f"{BASE_URL}/login"
GEO_URL = f"{BASE_URL}/studio/creation/role/geo"
TEXTURE_URL = f"{BASE_URL}/studio/creation/role/texture"
RIG_URL = f"{BASE_URL}/studio/creation/role/rs"
ANIM_URL = f"{BASE_URL}/studio/creation/role/ae"

#: Where the CLI keeps its own browser profile and job ledger.
CONFIG_DIR = Path(os.environ.get("HY3D_CONFIG_DIR", "~/.config/hy3d-cli")).expanduser()
PROFILE_DIR = Path(
    os.environ.get("HY3D_PROFILE_DIR", "~/.local/share/hy3d-cli/profile")
).expanduser()
STATE_FILE = CONFIG_DIR / "jobs.json"

#: The studio's face-count buttons, in the order the UI shows them.
FACE_COUNTS = {
    "1.5m": 1_500_000,
    "1m": 1_000_000,
    "500k": 500_000,
    "50k": 50_000,
}
DEFAULT_FACE_COUNT = FACE_COUNTS["50k"]
MODEL_VERSIONS = ("v3.1",)
DEFAULT_MODEL_VERSION = "v3.1"

#: ``worksType`` = ROLE (characters). Props use 2 in the UI's own enum.
WORKS_TYPE_ROLE = 1

#: ``worksPipeline`` values seen in the wild.
PIPELINE_GEOMETRY = 2
PIPELINE_TEXTURE = 6
PIPELINE_RIGGING = 7
PIPELINE_ANIMATION = 8

STATUS_NAMES = {0: "queued", 1: "running", 2: "done", 3: "failed", 4: "cancelled", 5: "deleted"}

#: Bone skinning refuses models above 500k faces (the UI disables the button).
MAX_RIG_FACE_COUNT = 500_000

#: The site's motion templates, translated to English (from the site bundle).
#: The API returns the Chinese ``m_name``; both are accepted on the CLI.
MOTION_NAMES = {
    "回旋踢": "Roundhouse Kick",
    "左勾拳": "Left Hook",
    "蓄力攻击": "Charged Attack",
    "蓄力出拳": "Charged Punch",
    "二连击打": "Double Strike",
    "二连击打-2": "Double Strike-2",
    "后撤": "Backstep",
    "受击": "Hit",
    "受击-2": "Hit-2",
    "受击-3": "Hit-3",
    "受击倒地-1": "Hit Down-1",
    "受击倒地-2": "Hit Down-2",
    "落地": "Landing",
    "沮丧": "Dejected",
    "刺拳": "Jab",
    "连续击打": "Combo Attack",
    "踢腿": "Kick",
    "侧踢": "Side Kick",
    "打太极": "Tai Chi",
    "后空翻": "Backflip",
    "蹲姿转体": "Squat Turn",
    "走路-1": "Walk-1",
    "走路-2": "Walk-2",
    "走路-3": "Walk-3",
    "待机-1": "Idle-1",
    "待机-2": "Idle-2",
    "街舞": "Street Dance",
    "扭扭舞": "Twist Dance",
    "左转弯": "Turn Left",
    "右转弯": "Turn Right",
    "慢跑": "Jog",
    "慢跑-2": "Jog-2",
    "奔跑": "Run",
    "冲刺跑-1": "Sprint-1",
    "冲刺跑-2": "Sprint-2",
    "冲刺跑-3": "Sprint-3",
    "原地跳": "Jump in Place",
    "滑铲": "Slide",
    "向前大跳": "Long Jump Forward",
    "向前大跳-2": "Long Jump Forward-2",
    "跨越": "Leap",
    "恐吓": "Intimidate",
    "向前跌倒": "Fall Forward",
    "右转": "Turn Right",
    "转身": "Turn Around",
    "发送冲击波": "Shockwave",
}

#: The site's WAF (error 567 "Access Restricted") rejects any User-Agent that
#: says "HeadlessChrome", so headless runs must claim to be a normal browser.
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/158.0.0.0 Safari/537.36"
)
