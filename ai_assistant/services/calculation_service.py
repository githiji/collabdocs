import ast
import re
from decimal import Decimal, DivisionByZero, InvalidOperation, localcontext


MAX_EXPRESSION_LENGTH = 200
MAX_ABS_VALUE = Decimal("1000000000000")
MAX_AST_NODES = 50
_PERCENT_PATTERN = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*%")


class CalculationError(ValueError):
    """Raised when an expression is invalid or exceeds calculation limits."""


def _bounded(value: Decimal) -> Decimal:
    if not value.is_finite() or abs(value) > MAX_ABS_VALUE:
        raise CalculationError("The calculation exceeds the supported numerical limit.")
    return value


def _evaluate(node: ast.AST, source: str) -> Decimal:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        if isinstance(node.value, bool):
            raise CalculationError("Only decimal numbers are supported.")
        token = ast.get_source_segment(source, node)
        if token is None:
            raise CalculationError("The calculation contains an invalid number.")
        return _bounded(Decimal(token))

    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _evaluate(node.operand, source)
        return _bounded(value if isinstance(node.op, ast.UAdd) else -value)

    if isinstance(node, ast.BinOp):
        left = _evaluate(node.left, source)
        right = _evaluate(node.right, source)
        if isinstance(node.op, ast.Add):
            result = left + right
        elif isinstance(node.op, ast.Sub):
            result = left - right
        elif isinstance(node.op, ast.Mult):
            result = left * right
        elif isinstance(node.op, ast.Div):
            if right == 0:
                raise CalculationError("Division by zero is not allowed.")
            result = left / right
        else:
            raise CalculationError("Use only numbers, parentheses, and +, -, *, /, or %.")
        return _bounded(result)

    raise CalculationError("Use only numbers, parentheses, and +, -, *, /, or %.")


def calculate_expression(expression: str) -> dict[str, str]:
    """Safely evaluate bounded arithmetic using an explicit AST allowlist."""
    if not isinstance(expression, str) or not expression.strip():
        raise CalculationError("Enter a calculation.")
    original = expression.strip()
    if len(original) > MAX_EXPRESSION_LENGTH:
        raise CalculationError("The calculation is too long.")

    normalized = _PERCENT_PATTERN.sub(r"(\1/100)", original)
    try:
        tree = ast.parse(normalized, mode="eval")
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise CalculationError(
            "Use only numbers, parentheses, and +, -, *, /, or %."
        ) from exc

    if sum(1 for _ in ast.walk(tree)) > MAX_AST_NODES:
        raise CalculationError("The calculation is too complex.")

    try:
        with localcontext() as context:
            context.prec = 50
            result = _evaluate(tree.body, normalized)
    except (InvalidOperation, DivisionByZero, OverflowError) as exc:
        raise CalculationError("The calculation could not be completed.") from exc

    result_text = format(result.normalize(), "f")
    if "." in result_text:
        result_text = result_text.rstrip("0").rstrip(".")

    return {
        "original_expression": original,
        "result": result_text,
        "explanation": f"{original} = {result_text}",
    }
