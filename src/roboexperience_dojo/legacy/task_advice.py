"""Explicit user advice for future versioned runs; never a success demonstration."""
from copy import deepcopy

ADVICE = {
    'H01': {
        'id': 'h01-user-forward-reach-before-embrace-v1',
        'source': 'user_instruction_20261130',
        'verification': 'unverified_user_suggestion',
        'original_text': '手臂尽可能向前伸，完全超过后再抱起',
        'prompt': (
            'H01 用户操作建议（尚未经过成功验证，不是专家成功事实）：'
            '抱箱时，先让双臂沿箱体两侧尽可能向前伸，充分越过箱体两侧后，'
            '再向内合拢建立抱持，然后抬起；避免手臂只停在靠近机器人的箱体前缘就开始上抬。'
            '这里的向前伸不表示强行伸到关节极限或穿过箱体。'
            '由你根据实时图像、触觉和运动学反馈判断是否伸到位及形成有效抱持，'
            '自主选择短动作并验证箱体确实随手臂离开桌面。'
        ),
    },
}


def task_advice(task):
    return deepcopy(ADVICE.get(task))
