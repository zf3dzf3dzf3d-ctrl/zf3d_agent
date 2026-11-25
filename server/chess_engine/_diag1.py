# -*- coding: utf-8 -*-
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
sys.path.insert(0, r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\server\chess_engine')
import cchess
print('module file:', cchess.__file__)
print('has initial_board:', hasattr(cchess, 'initial_board'), 'has gen_moves:', hasattr(cchess, 'gen_moves'))
b = cchess.initial_board() if hasattr(cchess, 'initial_board') else cchess.initial_board()
mv = cchess.gen_moves(b, 1)
print('red first moves count:', len(mv), 'first5:', mv[:5])
r = cchess.best_move(b, 1, difficulty=1, time_budget_ms=300)
print('best_move red:', r, 'is_valid:', cchess.is_valid_move(b, *r, 1) if r else None)
# 蹩马腿用例
b2 = [[0]*9 for _ in range(10)]
b2[9][4] = 11; b2[0][4] = 21
b2[7][4] = 14  # 红马
b2[6][4] = 17  # 塞腿
print('blocked(4,7)->(3,5):', cchess.is_valid_move(b2, 4, 7, 3, 5, 1))
b2[6][4] = 0
print('cleared(4,7)->(3,5):', cchess.is_valid_move(b2, 4, 7, 3, 5, 1))
print('all horse moves from(4,7):', [m for m in cchess.gen_moves(b2, 1)])
