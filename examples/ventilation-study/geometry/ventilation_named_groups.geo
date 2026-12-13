// P.I.E parametric geometry export
// OpenCASCADE solids from the solver-neutral engineering model.
// Review geometry, Boolean interfaces and physical groups before meshing.
// Solids remain separate; this export does not Boolean-fragment intersecting bodies.
SetFactory("OpenCASCADE");
Geometry.OCCBoundsUseStl = 1;
Mesh.MeshSizeMin = 0.025;
Mesh.MeshSizeMax = 0.25;
Mesh.MshFileVersion = 4.1;

Box(1) = {0, 0, 0, 18, 12, 4}; // Computational envelope

Box(2) = {2, 2, 0, 0.6, 1.2, 2}; // Server rack R01

Cylinder(3) = {9, 0.5, 2.5, 0, 0.5, 0, 0.3}; // Supply fan F01

Physical Surface("P.I.E / all model surfaces", 1000) = {Surface{:}};

Physical Volume("Room air", 1001) = {1};
Physical Volume("Unassigned / Server rack R01", 1002) = {2};
Physical Volume("Unassigned / Supply fan F01", 1003) = {3};

_pie_s1004_0() = Surface In BoundingBox {-1.8e-06, -1.8e-06, -1.8e-06, 18.0000018, 1.8e-06, 4.0000018};
Physical Surface("Supply_Inlet", 1004) = {_pie_s1004_0()};
_pie_s1005_0() = Surface In BoundingBox {-1.8e-06, 11.9999982, -1.8e-06, 18.0000018, 12.0000018, 4.0000018};
Physical Surface("Exhaust_Outlet", 1005) = {_pie_s1005_0()};
_pie_s1006_0() = Surface In BoundingBox {-1.2e-06, -1.2e-06, -1.2e-06, 1.2e-06, 12.0000012, 4.0000012};
_pie_s1006_1() = Surface In BoundingBox {17.9999988, -1.2e-06, -1.2e-06, 18.0000012, 12.0000012, 4.0000012};
Physical Surface("Side_Walls", 1006) = {_pie_s1006_0(), _pie_s1006_1()};
_pie_s1007_0() = Surface In BoundingBox {-1.8e-06, -1.8e-06, -1.8e-06, 18.0000018, 12.0000018, 1.8e-06};
Physical Surface("Floor", 1007) = {_pie_s1007_0()};
_pie_s1008_0() = Surface In BoundingBox {-1.8e-06, -1.8e-06, 3.9999982, 18.0000018, 12.0000018, 4.0000018};
Physical Surface("Ceiling", 1008) = {_pie_s1008_0()};

// Generate a 3D mesh with: gmsh -3 <this-file> -format msh4 -o model.msh
// P.I.E has not certified mesh quality or solver compatibility.
