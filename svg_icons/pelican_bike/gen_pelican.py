# -*- coding: utf-8 -*-
"""鹈鹕骑手：身体/尾羽/颈头/大喙喉囊/帽/围巾/双翅/双腿蹬踏动画
坐标约定：后轮(662,812) 前轮(898,812) 五通(780,812) 座管顶(780,694) 车把点(898,684)"""


def pelican_rider():
    p = []
    # ---- 远侧腿（暗调，脚沿曲柄圆蹬踏，与近脚180°反相）----
    leg_far_d = ("M788,636 Q796,726 746,812; M788,636 Q812,702 780,778; "
                 "M788,636 Q830,716 814,812; M788,636 Q818,744 780,846; "
                 "M788,636 Q796,726 746,812")
    p.append(f'''
<g stroke-linecap="round" fill="none" opacity=".92">
 <path stroke="#c9bfa8" stroke-width="17" d="M788,636 Q796,726 746,812">
  <animate attributeName="d" dur="4.5s" repeatCount="indefinite" calcMode="linear" values="{leg_far_d}"/>
 </path>
 <g>
  <animateMotion dur="4.5s" repeatCount="indefinite" path="M746,812 A34,34 0 1 1 814,812 A34,34 0 1 1 746,812"/>
  <path d="M-12,-4 q20,-4 34,3 q-14,11 -36,3 Z" fill="#d9a832"/>
 </g>
</g>''')
    # ---- 尾羽（扬起，飘动）----
    p.append('''
<g transform="translate(712,548)">
 <animateTransform attributeName="transform" type="rotate" additive="sum"
   values="0;6;0" dur="1.8s" repeatCount="indefinite"/>
 <path d="M6,-6 Q-58,-44 -96,-30 Q-58,-16 -14,4 Z" fill="#e8dfce"/>
 <path d="M4,8 Q-64,-8 -104,14 Q-60,18 -10,18 Z" fill="#d9cbae"/>
 <path d="M8,22 Q-52,30 -88,58 Q-44,52 -2,34 Z" fill="#c9bfa8"/>
</g>''')
    # ---- 身体+后翅+腿的基座 ----
    p.append('''
<g>
 <animateTransform attributeName="transform" type="translate"
   values="0 0; 0 -7; 0 0" dur="2.25s" repeatCount="indefinite"/>
 <ellipse cx="770" cy="560" rx="92" ry="78" fill="url(#bodyG)"/>
 <ellipse cx="770" cy="560" rx="92" ry="78" fill="none" stroke="#b8ab90" stroke-width="2" opacity=".5"/>
 <path d="M726,514 Q700,566 726,616 Q748,572 738,516 Z" fill="#efe7d6" opacity=".8"/>
 <path d="M756,600 q10,44 34,66 l10,-8 q-16,-24 -24,-62 Z" fill="#c9bfa8" opacity=".55"/>
 <path d="M806,540 Q848,560 852,606 Q818,588 800,556 Z" fill="#e8dfce"/>
</g>''')
    # ---- 颈+头+帽+围巾 ----
    p.append('''
<g>
 <animateTransform attributeName="transform" type="rotate"
   values="-1.6 820 520; 1.6 820 520; -1.6 820 520" dur="3.6s" repeatCount="indefinite"/>
 <path d="M812,522 Q836,470 862,442 Q890,412 920,404 L928,436 Q898,448 876,474 Q856,500 846,540 Z" fill="url(#bodyG)"/>
 <circle cx="922" cy="402" r="40" fill="url(#bodyG)"/>
 <circle cx="922" cy="402" r="40" fill="none" stroke="#b8ab90" stroke-width="2" opacity=".5"/>
 <circle cx="933" cy="392" r="8.5" fill="#2c2030"/>
 <circle cx="936" cy="389" r="2.8" fill="#fff"/>
 <path d="M956,390 q16,2 26,10" stroke="#c9bfa8" stroke-width="4" fill="none" stroke-linecap="round"/>
 <path d="M864,430 Q884,428 902,436 L896,452 Q878,446 862,448 Z" fill="#b8452e"/>
 <path d="M858,436 Q820,448 796,470" stroke="#b8452e" stroke-width="12" fill="none" stroke-linecap="round" opacity=".9">
   <animate attributeName="d" dur="2.1s" repeatCount="indefinite"
     values="M858,436 Q820,448 796,470; M858,436 Q824,438 806,462; M858,436 Q820,448 796,470"/>
 </path>
 <g transform="translate(922,376)">
  <path d="M-40,6 Q-40,-26 0,-26 Q40,-26 40,6 Q20,-4 0,-4 Q-20,-4 -40,6 Z" fill="url(#capG)"/>
  <path d="M38,2 Q66,4 70,14 Q56,18 36,12 Z" fill="#22384a"/>
  <circle cx="0" cy="-24" r="4" fill="#c9452c"/>
  <path d="M-20,-22 Q-8,-16 4,-16" stroke="#3f6e8c" stroke-width="2" fill="none" opacity=".7"/>
 </g>
</g>''')
    # ---- 大喙+喉囊 ----
    p.append(f'''
<g>
 <animateTransform attributeName="transform" type="rotate"
   values="-1.2 952 408; 1.2 952 408; -1.2 952 408" dur="3.6s" repeatCount="indefinite"/>
 <path d="M948,408 Q1010,414 1058,452 Q1062,458 1052,458 Q1000,432 944,424 Z" fill="url(#beakG)"/>
 <path d="M944,424 Q1012,436 1052,458 Q1042,498 988,492 Q948,486 938,446 Z" fill="{__import__('gen_base').C['pouch']}"/>
 <path d="M944,424 Q1012,436 1052,458" fill="none" stroke="#d9922b" stroke-width="3"/>
 <path d="M950,448 Q986,470 1024,470" fill="none" stroke="#e0a52f" stroke-width="2.5" opacity=".7"/>
</g>''')
    return ''.join(p)


def rider_front():
    """近侧翅膀（握把）+ 近侧腿（蹬踏），画在自行车之后"""
    p = []
    # 近侧翅→车把
    p.append('''
<g>
 <animateTransform attributeName="transform" type="translate"
   values="0 0; 0 -7; 0 0" dur="2.25s" repeatCount="indefinite"/>
 <path d="M806,524 Q858,580 898,662 Q906,684 898,690 Q884,692 872,678 Q836,616 788,566 Z" fill="url(#bodyG)"/>
 <path d="M806,524 Q858,580 898,662" fill="none" stroke="#b8ab90" stroke-width="2" opacity=".6"/>
 <path d="M846,604 Q862,632 878,654" stroke="#d9cbae" stroke-width="3" fill="none" opacity=".8"/>
 <ellipse cx="898" cy="688" rx="17" ry="13" fill="#f7f3ea"/>
 <ellipse cx="898" cy="688" rx="17" ry="13" fill="none" stroke="#b8ab90" stroke-width="1.5" opacity=".6"/>
</g>''')
    # ---- 近侧腿（蹬踏，脚沿曲柄圆整圆运动，右侧相位起；与远脚180°反相）----
    leg_near_d = ("M788,640 Q828,706 814,812; M788,640 Q822,744 780,846; "
                  "M788,640 Q800,726 746,812; M788,640 Q788,700 780,778; "
                  "M788,640 Q828,706 814,812")
    p.append(f'''
<g stroke-linecap="round" fill="none">
 <path stroke="#f7f3ea" stroke-width="19" d="M788,640 Q828,706 814,812">
  <animate attributeName="d" dur="4.5s" repeatCount="indefinite" calcMode="linear" values="{leg_near_d}"/>
 </path>
 <g>
  <animateMotion dur="4.5s" repeatCount="indefinite" path="M814,812 A34,34 0 1 1 746,812 A34,34 0 1 1 814,812"/>
  <path d="M-12,-4 q20,-4 34,3 q-14,11 -36,3 Z" fill="#f2b23a"/>
  <path d="M2,10 l4,12" stroke="#d9cbae" stroke-width="2" opacity=".7"/>
 </g>
</g>''')
    return ''.join(p)
