import ast
from pathlib import Path


def test_static_mobile_product_routes_precede_dynamic_product_detail_route():
    source_path = Path(__file__).parents[1] / "backend" / "rutas" / "productos.py"
    module = ast.parse(source_path.read_text(encoding="utf-8"))

    registered_get_routes = []
    for node in module.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            if decorator.func.attr != "get" or not decorator.args:
                continue
            route = decorator.args[0]
            if isinstance(route, ast.Constant) and isinstance(route.value, str):
                if node.name.endswith("_movil") or node.name == "obtener_producto_movil":
                    registered_get_routes.append((route.value, node.name))

    route_positions = {route: index for index, (route, _) in enumerate(registered_get_routes)}
    detail_position = route_positions["/{product_id}"]

    assert route_positions["/recommendations"] < detail_position
    assert route_positions["/personalized"] < detail_position
