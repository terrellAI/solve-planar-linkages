"""Build the complete review catalog from the original models and verifiers.

Importing this module creates no directories or artifacts. Only the explicit CLI
--out writes JSON; HTML compression belongs to build_review.py, after the whole
catalog and its evidence have been assembled. Original model numbers and declared
rigid membership remain unchanged by display or compression choices.
"""
from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
VERIFICATION_STEP_DEG = 0.1
TRACE_STEP_DEG = 1
REFERENCE_ANGLES_DEG = [0.0, 37.25, 90.0, 180.0, 270.0, 360.0]
CONFIRMED_GEOMETRY_SHA256 = "158efa66be5c81b6b00998a860b486619c390901ee5b604cccdcbff9a1110e6b"
CATEGORIES = {"基础连杆", "导杆与滑块", "复合机构", "轨迹机构", "尖顶凸轮", "边界验证"}

# These are declarations of confirmed topology and explanation, not solver rules.
# In particular, a sleeve centre is never made a fixed point of its guide body.
CASE_METADATA = [{'id': 'fourbar',
  'title': '铰链四杆',
  'category': '基础连杆',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '曲柄驱动闭合四杆，用两圆交点确定连杆与摇杆的共同铰点。',
  'focus': ['固定初始装配分支。', '三个运动杆长保持不变。', '观察曲柄整周与摇杆摆动的对应。'],
  'source': 'references/examples/fourbar.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'C',
  'default_component': 'y',
  'presentation': {'rigid_groups': [], 'material_points': []}},
 {'id': 'slider_0',
  'title': '对心曲柄滑块',
  'category': '导杆与滑块',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '滑块沿经过曲柄中心的水平导轨往复，位置由圆与直线求交确定。',
  'focus': ['导轨方向固定。', '检查整个套筒的有限接合范围。', '杆宽 8 mm、孔宽 10 mm，单侧间隙 1 mm。'],
  'source': 'references/examples/slider_0.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'C',
  'default_component': 'x',
  'presentation': {'rigid_groups': [], 'material_points': []}},
 {'id': 'slider_30',
  'title': '偏置曲柄滑块',
  'category': '导杆与滑块',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '将直导轨相对曲柄中心偏置 30 mm，比较输出位移随输入角的变化。',
  'focus': ['偏距属于几何条件。', '保留圆与直线求交的有向分支。', '输出位移由当前姿态直接计算。'],
  'source': 'references/examples/slider_30.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'C',
  'default_component': 'x',
  'presentation': {'rigid_groups': [], 'material_points': []}},
 {'id': 'slotted_lever',
  'title': '摆动导杆与滑动套筒',
  'category': '导杆与滑块',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '曲柄销沿摆动导杆滑动，导杆由固定支点和当前销的位置确定方向。',
  'focus': ['B 是滑动中心，不是导杆上的固定材料点。', 'D 与 T 属于同一导杆。', '套筒姿态跟随导杆方向。'],
  'source': 'references/examples/slotted_lever.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'D',
  'default_component': 'x',
  'presentation': {'rigid_groups': [['D', 'C', 'T']], 'material_points': ['D', 'T']}},
 {'id': 'slotter',
  'title': '插床机构',
  'category': '导杆与滑块',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '摆动导杆经输出连杆驱动水平滑块，逐级使用刚体变换与圆线求交。',
  'focus': ['区分移动导杆上的套筒与固定导轨滑块。', '导杆另一端位于支点的相反方向。', '两处移动副分别检查有限接合。'],
  'source': 'references/examples/slotter.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'E',
  'default_component': 'x',
  'presentation': {'rigid_groups': [['D', 'C', 'T']], 'material_points': ['T']}},
 {'id': 'press',
  'title': '连杆压床',
  'category': '复合机构',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '曲柄通过闭合四杆和刚体延长臂，驱动竖直输出滑块。',
  'focus': ['C、D、E 属于同一刚体。', '输出滑块沿竖直导轨运动。', '采样通过不等于连续可达证明。'],
  'source': 'references/examples/press.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'F',
  'default_component': 'y',
  'presentation': {'rigid_groups': [['C', 'D', 'E']], 'material_points': []}},
 {'id': 'case_6214',
  'title': '复合机构 6214 · 反向刚体臂',
  'category': '复合机构',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '同一摆动构件向固定支点两侧延伸，再通过连杆驱动竖直滑块。',
  'focus': ['C、D、E 共线且同属刚体。', 'E 位于支点 D 的另一侧。', '保留局部坐标的负号。'],
  'source': 'references/examples/case_6214.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'F',
  'default_component': 'y',
  'presentation': {'rigid_groups': [['C', 'D', 'E']], 'material_points': []}},
 {'id': 'case_6215',
  'title': '复合机构 6215 · 独立输出连杆',
  'category': '复合机构',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '摇杆与输出连杆共享 C 铰点，分别保持各自运动关系。',
  'focus': ['共享铰点不等于属于同一刚体。', 'C 处三个构件分别连接。', 'E 的滑动方向由固定导轨确定。'],
  'source': 'references/examples/case_6215.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'E',
  'default_component': 'y',
  'presentation': {'rigid_groups': [], 'material_points': []}},
 {'id': 'case_6216',
  'title': '复合机构 6216 · 三角刚体',
  'category': '复合机构',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '已确认的 ABC 三角刚体连接两级闭环，使用同一位姿计算其材料点。',
  'focus': ['A、B、C 属于同一刚体。', '三角形三条边均需保持不变。', '后级两圆求交继续保留既定分支。'],
  'source': 'references/examples/case_6216.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'D',
  'default_component': 'y',
  'presentation': {'rigid_groups': [['A', 'B', 'C']], 'material_points': []}},
 {'id': 'case_6217',
  'title': '复合机构 6217 · 共铰独立杆',
  'category': '复合机构',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '四杆共同铰点连接一根独立输出连杆，带动上方竖直滑块。',
  'focus': ['C 处连杆独立，不能合并为三角刚体。', '滑块位于已指定求交分支。', '检查全周输出与导轨范围。'],
  'source': 'references/examples/case_6217.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'E',
  'default_component': 'y',
  'presentation': {'rigid_groups': [], 'material_points': []}},
 {'id': 'film_advance',
  'title': '胶片进给爪四杆',
  'category': '轨迹机构',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '曲柄四杆驱动连杆上的延长爪，观察爪尖 E 的闭合轨迹。',
  'focus': ['B、C、K、E 共用刚体位姿。', '爪尖轨迹由局部材料点变换得到。', '未模拟胶片接触、夹持或实际进给。'],
  'source': 'references/examples/film_advance.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'E',
  'default_component': 'y',
  'presentation': {'rigid_groups': [['B', 'C', 'K', 'E']], 'material_points': ['K', 'E']}},
 {'id': 'hoeken',
  'title': 'Hoeken 近似直线机构',
  'category': '轨迹机构',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '采用 2∶1∶2.5∶2.5∶2.5 比例四杆，在指定角区间获得近似直线段。',
  'focus': ['E 是刚体材料点，不能投影到人为直线上。', '90°—270°区间投影行程为 160 mm。', '该区间按 1°采样的水平拟合偏差约 0.200 mm。'],
  'source': 'references/examples/hoeken.json',
  'dimension_note': '四杆子链采用 2∶1∶2.5∶2.5∶2.5 比例，以 40 mm 为曲柄长度的教学尺度。',
  'default_point': 'E',
  'default_component': 'y',
  'presentation': {'rigid_groups': [['B', 'C', 'E']], 'material_points': ['E']}},
 {'id': 'scott_russell_driven',
  'title': '曲柄驱动 Scott–Russell',
  'category': '轨迹机构',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '曲柄滑块驱动等长杆单元，利用中点关系产生理想竖直轨迹。',
  'focus': ['M 是 ST 中点，T=2M−S。', '等圆关系给出 T.x=0。', 'T 不添加额外导轨；S 的范围避开退化端点。'],
  'source': 'references/examples/scott_russell_driven.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'T',
  'default_component': 'y',
  'presentation': {'rigid_groups': [['S', 'M', 'T']], 'material_points': ['T']}},
 {'id': 'klann',
  'title': 'Klann 六杆步行机构',
  'category': '轨迹机构',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '依据专利初始姿态建立两组三角刚体，逐级求解足端 E 的轨迹。',
  'focus': ['BCK 与 KHE 是两个刚体。', '表中舍入坐标用于教学重建。', '未模拟足地接触、受力或行走稳定性。'],
  'source': 'references/examples/klann.json',
  'dimension_note': 'US6260862B1 表 1 伸展姿态坐标放大 100 倍；原表小数已舍入，并非精确制造尺寸。',
  'default_point': 'E',
  'default_component': 'y',
  'presentation': {'rigid_groups': [['B', 'C', 'K'], ['K', 'H', 'E']], 'material_points': ['E']}},
 {'id': 'confirmed_abd_slider',
  'title': '已确认 ABD 刚体与竖直滑块',
  'category': '复合机构',
  'kind': 'linkage',
  'primary': True,
  'playable': True,
  'description': '将已确认的 ABD 刚体、独立摇杆和竖直滑块按同一几何构造求解，并附该实例的连续区间证明。',
  'focus': ['A、B、D 属于同一刚体。', 'CB 是独立摇杆，DE 是独立连杆。', '连续证明仅适用于本例的固定尺寸与装配分支。 '],
  'source': 'docs/verified-example/model.json',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'E',
  'default_component': 'y',
  'presentation': {'rigid_groups': [['A', 'B', 'D']], 'material_points': []}},
 {'id': 'cam_standard_centered_cw',
  'title': '对心尖顶凸轮 · 顺时针',
  'category': '尖顶凸轮',
  'kind': 'cam',
  'primary': True,
  'playable': True,
  'description': '30 mm 升程，推程、远休止、回程、近休止依次为 180°、30°、90°、60°。',
  'focus': ['实际旋转、反转作图和行程游标同步。', '基圆使用虚线，偏置导杆始终与偏心圆相切。', '只验证理想规定接触几何。'],
  'source': 'references/examples/cam/stroke.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40,
             'offset': 0,
             'direction': 'clockwise',
             'law': {'type': 'harmonic',
                     'lift': 30,
                     'rise': 180,
                     'high_dwell': 30,
                     'return': 90,
                     'low_dwell': 60}}},
 {'id': 'cam_standard_centered_ccw',
  'title': '对心尖顶凸轮 · 逆时针',
  'category': '尖顶凸轮',
  'kind': 'cam',
  'primary': True,
  'playable': True,
  'description': '30 mm 升程，推程、远休止、回程、近休止依次为 180°、30°、90°、60°。',
  'focus': ['实际旋转、反转作图和行程游标同步。', '基圆使用虚线，偏置导杆始终与偏心圆相切。', '只验证理想规定接触几何。'],
  'source': 'references/examples/cam/stroke.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40,
             'offset': 0,
             'direction': 'counterclockwise',
             'law': {'type': 'harmonic',
                     'lift': 30,
                     'rise': 180,
                     'high_dwell': 30,
                     'return': 90,
                     'low_dwell': 60}}},
 {'id': 'cam_standard_left_cw',
  'title': '左偏 10 mm尖顶凸轮 · 顺时针',
  'category': '尖顶凸轮',
  'kind': 'cam',
  'primary': True,
  'playable': True,
  'description': '30 mm 升程，推程、远休止、回程、近休止依次为 180°、30°、90°、60°。',
  'focus': ['实际旋转、反转作图和行程游标同步。', '基圆使用虚线，偏置导杆始终与偏心圆相切。', '只验证理想规定接触几何。'],
  'source': 'references/examples/cam/stroke.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40,
             'offset': -10,
             'direction': 'clockwise',
             'law': {'type': 'harmonic',
                     'lift': 30,
                     'rise': 180,
                     'high_dwell': 30,
                     'return': 90,
                     'low_dwell': 60}}},
 {'id': 'cam_standard_left_ccw',
  'title': '左偏 10 mm尖顶凸轮 · 逆时针',
  'category': '尖顶凸轮',
  'kind': 'cam',
  'primary': True,
  'playable': True,
  'description': '30 mm 升程，推程、远休止、回程、近休止依次为 180°、30°、90°、60°。',
  'focus': ['实际旋转、反转作图和行程游标同步。', '基圆使用虚线，偏置导杆始终与偏心圆相切。', '只验证理想规定接触几何。'],
  'source': 'references/examples/cam/stroke.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40,
             'offset': -10,
             'direction': 'counterclockwise',
             'law': {'type': 'harmonic',
                     'lift': 30,
                     'rise': 180,
                     'high_dwell': 30,
                     'return': 90,
                     'low_dwell': 60}}},
 {'id': 'cam_standard_right_cw',
  'title': '右偏 10 mm尖顶凸轮 · 顺时针',
  'category': '尖顶凸轮',
  'kind': 'cam',
  'primary': True,
  'playable': True,
  'description': '30 mm 升程，推程、远休止、回程、近休止依次为 180°、30°、90°、60°。',
  'focus': ['实际旋转、反转作图和行程游标同步。', '基圆使用虚线，偏置导杆始终与偏心圆相切。', '只验证理想规定接触几何。'],
  'source': 'references/examples/cam/stroke.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40,
             'offset': 10,
             'direction': 'clockwise',
             'law': {'type': 'harmonic',
                     'lift': 30,
                     'rise': 180,
                     'high_dwell': 30,
                     'return': 90,
                     'low_dwell': 60}}},
 {'id': 'cam_standard_right_ccw',
  'title': '右偏 10 mm尖顶凸轮 · 逆时针',
  'category': '尖顶凸轮',
  'kind': 'cam',
  'primary': True,
  'playable': True,
  'description': '30 mm 升程，推程、远休止、回程、近休止依次为 180°、30°、90°、60°。',
  'focus': ['实际旋转、反转作图和行程游标同步。', '基圆使用虚线，偏置导杆始终与偏心圆相切。', '只验证理想规定接触几何。'],
  'source': 'references/examples/cam/stroke.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40,
             'offset': 10,
             'direction': 'counterclockwise',
             'law': {'type': 'harmonic',
                     'lift': 30,
                     'rise': 180,
                     'high_dwell': 30,
                     'return': 90,
                     'low_dwell': 60}}},
 {'id': 'cam_confirmed_20mm_ccw',
  'title': '已确认对心凸轮 · 20 mm 升程',
  'category': '尖顶凸轮',
  'kind': 'cam',
  'primary': True,
  'playable': True,
  'description': '已确认文档案例：逆时针输入，四阶段依次为 60°、20°、40°、240°。',
  'focus': ['θ=30°时 s=10 mm，实际尖顶为 (0,50) mm。', '轮廓点为 (25,43.301270…) mm。', '分段边界位置与速度连续，加速度不连续。 '],
  'source': 'docs/cam-example/stroke.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40,
             'offset': 0,
             'direction': 'counterclockwise',
             'law': {'type': 'harmonic',
                     'lift': 20,
                     'rise': 60,
                     'high_dwell': 20,
                     'return': 40,
                     'low_dwell': 240}}},
 {'id': 'cam_zero_centered',
  'title': '零行程边界 · 对心',
  'category': '边界验证',
  'kind': 'cam',
  'primary': False,
  'playable': True,
  'description': '零行程控制例：尖顶高度不变，反转轮廓始终位于半径 40 mm 的基圆。',
  'focus': ['这是退化边界校验，不是另一种运动规律。', '偏距为零时偏心圆退化，不应执行除以偏距。 '],
  'source': 'scripts/test_cam.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40, 'offset': 0, 'direction': 'clockwise', 'law': {'type': 'zero'}}},
 {'id': 'cam_zero_left',
  'title': '零行程边界 · 左偏',
  'category': '边界验证',
  'kind': 'cam',
  'primary': False,
  'playable': True,
  'description': '零行程控制例：尖顶高度不变，反转轮廓始终位于半径 40 mm 的基圆。',
  'focus': ['这是退化边界校验，不是另一种运动规律。', '偏距为零时偏心圆退化，不应执行除以偏距。 '],
  'source': 'scripts/test_cam.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40, 'offset': -10, 'direction': 'clockwise', 'law': {'type': 'zero'}}},
 {'id': 'cam_zero_right',
  'title': '零行程边界 · 右偏',
  'category': '边界验证',
  'kind': 'cam',
  'primary': False,
  'playable': True,
  'description': '零行程控制例：尖顶高度不变，反转轮廓始终位于半径 40 mm 的基圆。',
  'focus': ['这是退化边界校验，不是另一种运动规律。', '偏距为零时偏心圆退化，不应执行除以偏距。 '],
  'source': 'scripts/test_cam.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40, 'offset': 10, 'direction': 'clockwise', 'law': {'type': 'zero'}}},
 {'id': 'cam_sampled_721',
  'title': '离散行程 · 721 点线性插值',
  'category': '边界验证',
  'kind': 'cam',
  'primary': False,
  'playable': True,
  'description': '将 30 mm 半余弦行程每 0.5°采样，再按线性插值调用统一凸轮构造。',
  'focus': ['输入角必须严格递增并包含 0°、360°。', '插值函数与原解析式之间存在离散近似误差。 '],
  'source': 'scripts/test_cam.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40, 'offset': -10, 'direction': 'clockwise', 'law': {'type': 'sampled'}}},
 {'id': 'cam_jump_diagnostic',
  'title': '不连续行程 · 诊断反例',
  'category': '边界验证',
  'kind': 'cam',
  'primary': False,
  'playable': False,
  'description': '100°与 200°附近出现行程跳变；用于说明几何采样校验不能证明连续运动。',
  'focus': ['此项不自动播放，不作为正常运动示例。', '报告的 passed 仅表示采样点的几何恒等关系成立。', 'continuous_proven=false；需要额外分析分段边界。 '],
  'source': 'scripts/test_cam.py',
  'dimension_note': '教学示例尺寸，单位 mm；未从机构图片测量，不代表实际机器尺寸。',
  'default_point': 'tip',
  'default_component': 's',
  'config': {'base_radius': 40, 'offset': 0, 'direction': 'clockwise', 'law': {'type': 'jump-test'}},
  'diagnostic': {'expected': 'sampled_geometry_only',
                 'continuous': False,
                 'discontinuity_angles': [100, 200],
                 'message': '此行程在 100°和 200°发生跳变。几何采样报告通过不表示运动连续；禁用自动播放。'}}]


def _native(value: Any) -> Any:
    """Preserve numbers while rejecting every NaN/Infinity before serialization."""
    if isinstance(value, np.ndarray):
        return _native(value.tolist())
    if isinstance(value, np.generic):
        return _native(value.item())
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise ValueError("JSON object keys must be strings")
        return {key: _native(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_native(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("nonfinite number in review catalog")
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    raise TypeError("unsupported catalog value: " + type(value).__name__)


def _reject_constant(value: str) -> None:
    raise ValueError("nonfinite JSON constant: " + value)


def _json_bytes(value: Any) -> bytes:
    return json.dumps(_native(value), ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _source_path(root: Path, name: str) -> Path:
    path = Path(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name:
        raise ValueError("source must be a repository-relative path: " + name)
    full = root / path
    if not full.is_file():
        raise ValueError("source file is missing: " + name)
    return full


def _load_declared_function(path: Path, name: str, globals_: dict[str, Any]):
    """Load a named pure function without running a document's export actions."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    matches = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name]
    if len(matches) != 1:
        raise ValueError(f"expected exactly one {name} function in {path}")
    module = ast.Module(body=matches, type_ignores=[])
    namespace = {"__builtins__": __builtins__, **globals_}
    exec(compile(ast.fix_missing_locations(module), str(path), "exec"), namespace)
    return namespace[name]


def _geometry_hash(model: dict[str, Any]) -> str:
    geometry = {key: model[key] for key in ("fixed", "plan", "lengths", "guides")}
    raw = json.dumps(geometry, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _continuous_proof(root: Path, model: dict[str, Any]) -> dict[str, Any]:
    # The source proof has fixed dimensions. Never attach it to a changed model.
    if _geometry_hash(model) != CONFIRMED_GEOMETRY_SHA256:
        raise ValueError("confirmed-model geometry changed; its fixed-dimension proof must be rederived")
    from mpmath import iv
    function = _load_declared_function(root / "docs/verified-example/reproduce.py",
                                      "interval_proof", {"math": math, "iv": iv})
    old_precision = iv.dps
    try:
        report = function(3600)
    finally:
        iv.dps = old_precision
    if not report.get("passed") or report.get("interval_count") != 3600:
        raise ValueError("continuous interval proof did not pass")
    return _native(report)


def _validate_presentation(case: dict[str, Any], point_names: set[str]) -> None:
    presentation = case["presentation"]
    if set(presentation) != {"rigid_groups", "material_points"}:
        raise ValueError(case["id"] + ": presentation must declare groups and material points")
    groups, materials = presentation["rigid_groups"], presentation["material_points"]
    if len(materials) != len(set(materials)) or not set(materials) <= point_names:
        raise ValueError(case["id"] + ": unknown or duplicate material point")
    for group in groups:
        if len(group) < 3 or len(group) != len(set(group)) or not set(group) <= point_names:
            raise ValueError(case["id"] + ": invalid rigid group reference")
    for guide in case["model"].get("guides", []):
        if guide["point"] in materials:
            raise ValueError(case["id"] + ": sliding centre cannot be a material-only point")
        if "origin_point" in guide:
            referenced = {guide["origin_point"], guide["through_point"]}
            if not referenced <= point_names:
                raise ValueError(case["id"] + ": unknown moving-guide reference")
            for group in groups:
                if referenced <= set(group) and guide["point"] in group:
                    raise ValueError(case["id"] + ": sliding centre fixed to its guide body")


def _bounds(cloud: list[Any]) -> dict[str, list[float]]:
    points = np.asarray(cloud, dtype=float)
    if points.ndim != 2 or points.shape[1] != 2 or not np.all(np.isfinite(points)):
        raise ValueError("bounds require finite planar points")
    low, high = points.min(axis=0), points.max(axis=0)
    padding = max(8.0, float(np.max(high - low)) * 0.035)
    return {"min": (low - padding).tolist(), "max": (high + padding).tolist()}


def _linkage_case(metadata: dict[str, Any], root: Path, linkage: Any, animation_poses: Any) -> dict[str, Any]:
    case = copy.deepcopy(metadata)
    raw = _source_path(root, case["source"]).read_text(encoding="utf-8")
    case["model"] = json.loads(raw, parse_constant=_reject_constant)
    model = case["model"]
    names = set(model["fixed"]) | {step["out"] for step in model["plan"]}
    if case["default_point"] not in names or case["default_component"] not in {"x", "y"}:
        raise ValueError(case["id"] + ": invalid output point or component")
    _validate_presentation(case, names)
    case["report"] = _native(linkage.verify(model, VERIFICATION_STEP_DEG))
    if not case["report"].get("passed"):
        raise ValueError(case["id"] + ": linkage verification failed: " + str(case["report"]))
    animation_points, animation = animation_poses(model, frames=300)
    case["animation"] = _native(animation)
    if not animation.get("passed"):
        raise ValueError(case["id"] + ": animation verification failed")
    # Preserve the original viewport envelope: all 300 animation poses and all
    # 361 trace poses, plus complete finite-guide corners and an outer margin.
    # Constraint verification above independently retains its 0.1-degree grid.
    cloud = []
    viewport_poses = animation_points + [linkage.solve(model, float(a)) for a in range(361)]
    for points in viewport_poses:
        cloud.extend(points.values())
        for guide in model.get("guides", []):
            origin, axis = linkage.guide_frame(guide, points)
            normal = np.array([-axis[1], axis[0]])
            half = guide["hole_width"] / 2 + 4
            for end in (guide["lo"], guide["hi"]):
                for side in (-half, half):
                    cloud.append(origin + end * axis + side * normal)
    case["bounds"] = _bounds(cloud)
    index = 0 if case["default_component"] == "x" else 1
    case["trace"] = []
    for angle in range(0, 361, TRACE_STEP_DEG):
        output = linkage.solve(model, float(angle))[case["default_point"]]
        case["trace"].append({"theta": angle, "x": float(output[0]),
                              "y": float(output[1]), "value": float(output[index])})
    case["reference_samples"] = [
        {"theta": angle, "points": _native(linkage.solve(model, angle))}
        for angle in REFERENCE_ANGLES_DEG
    ]
    if case["id"] == "confirmed_abd_slider":
        case["continuous_proof"] = _continuous_proof(root, model)
    return case


def _harmonic(law: dict[str, Any], angle: float) -> float:
    rise, dwell, fall = law["rise"], law["high_dwell"], law["return"]
    if not (0 <= angle <= 360 and rise > 0 and fall > 0 and dwell >= 0
            and law["low_dwell"] >= 0 and law["lift"] >= 0
            and rise + dwell + fall + law["low_dwell"] == 360):
        raise ValueError("invalid declared harmonic law")
    if angle < rise:
        return law["lift"] / 2 * (1 - math.cos(math.pi * angle / rise))
    if angle < rise + dwell:
        return float(law["lift"])
    if angle < rise + dwell + fall:
        return law["lift"] / 2 * (1 + math.cos(math.pi * (angle - rise - dwell) / fall))
    return 0.0


def _cam_case(metadata: dict[str, Any], root: Path, cam_module: Any,
              source_strokes: dict[str, Any]) -> dict[str, Any]:
    case = copy.deepcopy(metadata)
    config, law = case["config"], case["config"]["law"]
    kind = law["type"]
    if kind == "harmonic":
        stroke = source_strokes[case["source"]]
        for angle in np.linspace(0, 360, 3601):
            if not math.isclose(float(stroke(angle)), _harmonic(law, float(angle)),
                                rel_tol=1e-14, abs_tol=1e-12):
                raise ValueError(case["id"] + ": declared browser law disagrees with source stroke")
    elif kind == "zero":
        stroke = lambda angle: 0.0
    elif kind == "sampled":
        angles = np.linspace(0, 360, 721)
        values = [source_strokes["references/examples/cam/stroke.py"](a) for a in angles]
        law.update(angles=angles.tolist(), values=_native(values))
        stroke = lambda angle: float(np.interp(angle, angles, values))
    elif kind == "jump-test":
        stroke = lambda angle: 10 if 100 < angle < 200 else 0
        if case["playable"] or case["primary"]:
            raise ValueError("jump diagnostic must not be a primary playable case")
    else:
        raise ValueError("unsupported cam law: " + str(kind))
    cam = cam_module.Cam(stroke, config["base_radius"], config["offset"], config["direction"])
    case["report"] = _native(cam_module.verify_cam(cam, step=VERIFICATION_STEP_DEG))
    if not case["report"].get("passed") or case["report"].get("continuous_proven"):
        raise ValueError(case["id"] + ": cam report must remain sampled geometry evidence")
    # Rotation of the complete sampled profile is enclosed at every pose.
    radius = max(float(np.linalg.norm(cam.pose(float(a))["profile"]))
                 for a in np.linspace(0, 360, 3601))
    case["bounds"] = _bounds([[-radius, -radius], [radius, radius]])
    case["trace"] = []
    for angle in range(0, 361, TRACE_STEP_DEG):
        pose = cam.pose(float(angle))
        case["trace"].append({"theta": angle, "x": float(pose["tip"][0]),
                              "y": float(pose["tip"][1]), "value": pose["stroke"]})
    case["reference_samples"] = [
        {"theta": angle, "pose": _native(cam.pose(angle))} for angle in REFERENCE_ANGLES_DEG
    ]
    return case


def validate(catalog: dict[str, Any]) -> None:
    """Check identities, references, complete traces and evidence semantics."""
    if catalog.get("schema_version") != 1:
        raise ValueError("unsupported review catalog schema")
    cases = catalog["cases"]
    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case id")
    for case in cases:
        if case["kind"] not in {"linkage", "cam"} or case["category"] not in CATEGORIES:
            raise ValueError("unknown case kind or category")
        if type(case["primary"]) is not bool or type(case["playable"]) is not bool:
            raise ValueError("case flags must be booleans")
        if len(case["trace"]) != 361 or [p["theta"] for p in case["trace"]] != list(range(361)):
            raise ValueError(case["id"] + ": incomplete one-degree trace")
        if [row["theta"] for row in case["reference_samples"]] != REFERENCE_ANGLES_DEG:
            raise ValueError(case["id"] + ": reference angles changed")
        if case["kind"] == "linkage":
            names = set(case["model"]["fixed"]) | {s["out"] for s in case["model"]["plan"]}
            _validate_presentation(case, names)
            if any(set(sample["points"]) != names for sample in case["reference_samples"]):
                raise ValueError(case["id"] + ": incomplete reference pose")
        if "continuous_proof" in case and case["id"] != "confirmed_abd_slider":
            raise ValueError("the confirmed-example proof cannot transfer to another case")
        if case["id"] == "cam_jump_diagnostic":
            if case["primary"] or case["playable"] or case["report"]["continuous_proven"]:
                raise ValueError("discontinuous diagnostic incorrectly advertised as continuous playback")
    expected = {"linkages": sum(c["primary"] and c["kind"] == "linkage" for c in cases),
                "cams": sum(c["primary"] and c["kind"] == "cam" for c in cases),
                "primary": sum(c["primary"] for c in cases),
                "diagnostics": sum(not c["primary"] for c in cases), "total": len(cases)}
    if catalog["counts"] != expected:
        raise ValueError("case counts disagree with catalog")
    _json_bytes(catalog)


validate_catalog = validate


def build_catalog(root: Path | str = ROOT) -> dict[str, Any]:
    root = Path(root).resolve()
    source_examples = {p.relative_to(root).as_posix()
                       for p in (root / "references/examples").glob("*.json")}
    declared_examples = {c["source"] for c in CASE_METADATA if c["kind"] == "linkage"
                         and c["source"].startswith("references/examples/")}
    if source_examples != declared_examples:
        raise ValueError("model inventory mismatch; missing or extra declarations: "
                         + repr(sorted(source_examples ^ declared_examples)))
    # Import only the side-effect-free numerical modules; no rendering/export call.
    import_path = str(root / "scripts")
    sys.path.insert(0, import_path)
    try:
        import linkage
        import cam
        from run_model import animation_poses
    finally:
        sys.path.remove(import_path)
    strokes = {name: _load_declared_function(_source_path(root, name), "stroke", {"math": math})
               for name in ("references/examples/cam/stroke.py", "docs/cam-example/stroke.py")}
    cases = [_linkage_case(meta, root, linkage, animation_poses) if meta["kind"] == "linkage"
             else _cam_case(meta, root, cam, strokes) for meta in CASE_METADATA]
    counts = {"linkages": sum(c["primary"] and c["kind"] == "linkage" for c in cases),
              "cams": sum(c["primary"] and c["kind"] == "cam" for c in cases),
              "primary": sum(c["primary"] for c in cases),
              "diagnostics": sum(not c["primary"] for c in cases), "total": len(cases)}
    files = {case["source"] for case in cases} | {
        "scripts/linkage.py", "scripts/cam.py", "scripts/run_model.py", "scripts/review_data.py",
        "scripts/test_cam.py", "docs/verified-example/reproduce.py",
        "references/mechanism-catalog.md", "references/contact-switching.md",
        "references/examples/cam/stroke.py", "docs/cam-example/stroke.py",
    }
    hashes = {name: hashlib.sha256(_source_path(root, name).read_bytes()).hexdigest()
              for name in sorted(files)}
    result = _native({"schema_version": 1, "cases": cases, "counts": counts,
        "sources": {"files": hashes,
                    "scope": "全部现有固定拓扑模型、两套凸轮行程及相关边界配置。槽轮仅有推导，无已验证运行案例。",
                    "verification_step_deg": VERIFICATION_STEP_DEG,
                    "trace_step_deg": TRACE_STEP_DEG,
                    "reference_angles_deg": REFERENCE_ANGLES_DEG}})
    validate(result)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path, required=True, help="explicit destination for the full UTF-8 catalog")
    args = parser.parse_args(argv)
    catalog = build_catalog(args.root)
    raw = _json_bytes(catalog) + b"\n"
    output = args.out.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(raw)
    print(json.dumps({"out": str(output), "bytes": len(raw), "counts": catalog["counts"]},
                     ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
