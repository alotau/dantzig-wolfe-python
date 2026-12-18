Minimize
 obj: x1 + 2 x2 + 3 y1 + 4 y2
Subject To
 block1_capacity: x1 + x2 <= 10
 block2_capacity: y1 + y2 <= 8
 shared_capacity: x1 + y1 <= 6
Bounds
 1 <= x1 <= 5
 1 <= x2 <= 5
 1 <= y1 <= 4
 1 <= y2 <= 4
End
