import os
import unittest

os.environ["JWT_SECRET"] = "test-secret-that-is-at-least-32-bytes-long"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from app import app, db, ensure_single_market_data_backfill
from models.category import Category
from models.market import Market
from models.order import Order
from models.product import Product
from models.sale import Sale
from models.user import User


class SingleMarketBackfillTests(unittest.TestCase):
    def setUp(self):
        self.ctx = app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def test_assigns_legacy_data_when_one_market_exists(self):
        market = Market(name="Old Restaurant")
        db.session.add(market)
        db.session.flush()
        mid = market.id
        owner = User(name="Owner", username="owner", password="", role="admin")
        root = User(name="Root", username="root", password="", role="super_admin")
        category = Category(name="Meals")
        product = Product(name="Rice", price=10, stock=1)
        sale = Sale(total=10)
        order = Order(total=10)
        db.session.add_all([owner, root, category, product, sale, order])
        db.session.commit()

        ensure_single_market_data_backfill()

        self.assertEqual(owner.market_id, mid)
        self.assertIsNone(root.market_id)
        self.assertEqual(category.market_id, mid)
        self.assertEqual(product.market_id, mid)
        self.assertEqual(sale.market_id, mid)
        self.assertEqual(order.market_id, mid)

    def test_leaves_data_unassigned_when_market_owner_is_ambiguous(self):
        db.session.add_all([Market(name="One"), Market(name="Two"), Product(name="Legacy", price=10)])
        db.session.commit()

        ensure_single_market_data_backfill()

        self.assertIsNone(Product.query.one().market_id)


if __name__ == "__main__":
    unittest.main()
