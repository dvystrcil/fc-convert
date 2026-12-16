# SPDX-License-Identifier: GPL-3.0-or-later
"""Small STL meshes for the tests (binary STL bytes, stdlib only)."""
import struct


def binary(tris):
    """binary STL bytes for a list of triangles ((x, y, z), (x, y, z), (x, y, z))"""
    out = [b"fc-convert test".ljust(80, b" "), struct.pack("<I", len(tris))]
    for a, b, c in tris:
        out.append(struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0))
    return b"".join(out)


def box_tris(x0, y0, z0, x1, y1, z1):
    """12 outward-facing triangles of an axis-aligned box"""
    p = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    #  0 (x0,y0,z0) 1 (x1,y0,z0) 2 (x0,y1,z0) 3 (x1,y1,z0) 4..7 the same at z1
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    tris = []
    for a, b, c, d in quads:
        tris += [(p[a], p[b], p[c]), (p[a], p[c], p[d])]
    return tris


def cube(size=10.0):
    return binary(box_tris(0, 0, 0, size, size, size))


def open_cube(size=10.0):
    """a cube missing one triangle: not closed"""
    return binary(box_tris(0, 0, 0, size, size, size)[:-1])


def folded_cube(size=10.0):
    """one closed body whose top is pushed down through its bottom: it crosses itself"""
    tris = box_tris(0, 0, 0, size, size, size)
    def push(v): return (v[0], v[1], -size) if v[2] == size and v[0] == size and v[1] == size else v
    return binary([tuple(push(v) for v in t) for t in tris])
