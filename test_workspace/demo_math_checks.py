import unittest


def add(a: int, b: int) -> int:
    return a + b


class TestMath(unittest.TestCase):
    def test_add_pass(self) -> None:
        self.assertEqual(add(2, 3), 5)

    def test_add_intentional_fail(self) -> None:
        # Kept separate so we can run passing and failing tests deterministically.
        self.assertEqual(add(2, 2), 5)


if __name__ == "__main__":
    unittest.main()
