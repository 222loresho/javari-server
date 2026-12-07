import os
import unittest

os.environ["JWT_SECRET"] = "test-secret-that-is-at-least-32-bytes-long"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from app import app, db, ensure_single_market_data_backfill
from flask_jwt_extended import create_access_token
from models.category import Category
from models.market import Market
from models.order import Order, OrderItem
from models.product import Product
from models.sale import Sale, SaleItem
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

    def test_superadmin_market_delete_removes_tenant_users_and_records(self):
        market = Market(name="Delete Me")
        db.session.add(market)
        db.session.flush()
        owner = User(name="Owner", username="owner", password="", role="admin", market_id=market.id)
        root = User(name="Root", username="root", password="", role="super_admin")
        category = Category(name="Meals", market_id=market.id)
        db.session.add_all([owner, root, category])
        db.session.flush()
        product = Product(name="Rice", price=10, stock=1, market_id=market.id, category_id=category.id)
        db.session.add(product)
        db.session.flush()
        order = Order(total=10, cashier_id=owner.id, market_id=market.id)
        sale = Sale(total=10, cashier_id=owner.id, market_id=market.id)
        db.session.add_all([order, sale])
        db.session.flush()
        db.session.add_all([
            OrderItem(order_id=order.id, product_id=product.id, quantity=1, price=10, subtotal=10),
            SaleItem(sale_id=sale.id, product_id=product.id, quantity=1, price=10, subtotal=10),
        ])
        db.session.commit()
        market_id, root_id = market.id, root.id
        token = create_access_token(identity=str(root_id))

        response = app.test_client().delete(
            f"/api/superadmin/markets/{market_id}",
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertIsNone(db.session.get(Market, market_id))
        self.assertEqual(User.query.filter_by(market_id=market_id).count(), 0)
        self.assertEqual(Product.query.filter_by(market_id=market_id).count(), 0)
        self.assertEqual(Category.query.filter_by(market_id=market_id).count(), 0)
        self.assertEqual(Order.query.filter_by(market_id=market_id).count(), 0)
        self.assertEqual(Sale.query.filter_by(market_id=market_id).count(), 0)
        self.assertIsNotNone(db.session.get(User, root_id))

    def test_clear_tables_removes_all_order_statuses_and_bills_for_selected_market(self):
        market = Market(name="Clear Me")
        other_market = Market(name="Keep Me")
        root = User(name="Root", username="root", password="", role="super_admin")
        db.session.add_all([market, other_market, root])
        db.session.flush()
        orders = [
            Order(status=status, total=1, market_id=market.id)
            for status in ("pending", "submitted", "confirmed")
        ]
        other_order = Order(status="confirmed", total=1, market_id=other_market.id)
        bills = [Sale(total=1, market_id=market.id), Sale(total=1, market_id=other_market.id)]
        db.session.add_all([*orders, other_order, *bills])
        db.session.flush()
        db.session.add_all([
            *(OrderItem(order_id=order.id, quantity=1, price=1, subtotal=1) for order in orders),
            OrderItem(order_id=other_order.id, quantity=1, price=1, subtotal=1),
            SaleItem(sale_id=bills[0].id, quantity=1, price=1, subtotal=1),
            SaleItem(sale_id=bills[1].id, quantity=1, price=1, subtotal=1),
        ])
        db.session.commit()
        market_id, other_market_id = market.id, other_market.id
        token = create_access_token(identity=str(root.id))

        response = app.test_client().post(
            "/api/superadmin/orders/clear",
            json={"market_id": market_id},
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()["orders_removed"], 3)
        self.assertEqual(response.get_json()["bills_removed"], 1)
        self.assertEqual(Order.query.filter_by(market_id=market_id).count(), 0)
        self.assertEqual(Sale.query.filter_by(market_id=market_id).count(), 0)
        self.assertEqual(Order.query.filter_by(market_id=other_market_id).count(), 1)
        self.assertEqual(Sale.query.filter_by(market_id=other_market_id).count(), 1)


if __name__ == "__main__":
    unittest.main()
