import os
import unittest

os.environ["JWT_SECRET"] = "test-secret-that-is-at-least-32-bytes-long"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from app import app, db
from flask_jwt_extended import create_access_token
from menu_catalog import MENU_CATALOG, sync_menu
from models.audit_log import AuditLog
from models.category import Category
from models.market import Market
from models.product import Product
from models.user import User


class MarketMenuCatalogTests(unittest.TestCase):
    def setUp(self):
        self.ctx = app.app_context()
        self.ctx.push()
        db.drop_all()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        self.ctx.pop()

    def make_market(self, name):
        market = Market(name=name)
        db.session.add(market)
        db.session.flush()
        return market

    def test_backbone_has_55_items_and_seeds_zero_stock_per_market(self):
        market = self.make_market("New Market")
        expected = sum(len(items) for _, items in MENU_CATALOG)

        added = sync_menu(market.id)

        products = Product.query.filter_by(market_id=market.id).all()
        categories = Category.query.filter_by(market_id=market.id).all()
        self.assertEqual(expected, 55)
        self.assertEqual(added, 55)
        self.assertEqual(len(products), 55)
        self.assertTrue(all(product.stock == 0 for product in products))
        self.assertTrue(all(product.category_id for product in products))
        self.assertTrue(all(category.market_id == market.id for category in categories))

    def test_sync_is_idempotent_and_preserves_existing_edits(self):
        market = self.make_market("Existing Market")
        self.assertEqual(sync_menu(market.id), 55)
        product = Product.query.filter_by(market_id=market.id, name="Garlic Fries").one()
        product.price = 777
        product.stock = 9
        db.session.commit()

        added = sync_menu(market.id)

        self.assertEqual(added, 0)
        self.assertEqual(Product.query.filter_by(market_id=market.id).count(), 55)
        self.assertEqual(product.price, 777)
        self.assertEqual(product.stock, 9)

    def test_sync_does_not_match_products_from_another_market(self):
        source = self.make_market("Freetown")
        target = self.make_market("New Market")
        source_category = Category(name="Chips and sides", market_id=source.id)
        db.session.add(source_category)
        db.session.flush()
        source_product = Product(
            name="Garlic Fries", price=123, stock=4,
            market_id=source.id, category_id=source_category.id,
        )
        db.session.add(source_product)
        db.session.commit()

        added = sync_menu(target.id)

        target_product = Product.query.filter_by(
            market_id=target.id, name="Garlic Fries"
        ).one()
        self.assertEqual(added, 55)
        self.assertEqual(target_product.stock, 0)
        self.assertEqual(target_product.price, 400)
        self.assertEqual(source_product.stock, 4)
        self.assertEqual(source_product.price, 123)

    def test_superadmin_seed_endpoint_is_scoped_and_idempotent(self):
        market = self.make_market("New Market")
        root = User(name="Root", username="root", password="", role="super_admin")
        db.session.add(root)
        db.session.commit()
        token = create_access_token(identity=str(root.id))
        client = app.test_client()
        headers = {"Authorization": f"Bearer {token}"}

        first = client.post(
            f"/api/superadmin/markets/{market.id}/products/seed-menu",
            headers=headers,
        )
        second = client.post(
            f"/api/superadmin/markets/{market.id}/products/seed-menu",
            headers=headers,
        )

        self.assertEqual(first.status_code, 200, first.get_json())
        self.assertEqual(first.get_json()["catalog_count"], 55)
        self.assertEqual(first.get_json()["added"], 55)
        self.assertEqual(second.status_code, 200, second.get_json())
        self.assertEqual(second.get_json()["added"], 0)
        self.assertEqual(Product.query.filter_by(market_id=market.id).count(), 55)
        self.assertEqual(AuditLog.query.filter_by(action="market.menu.seed").count(), 2)

    def test_market_admin_cannot_seed_a_catalog(self):
        market = self.make_market("Market")
        admin = User(
            name="Admin", username="admin", password="", role="admin",
            market_id=market.id,
        )
        db.session.add(admin)
        db.session.commit()
        token = create_access_token(identity=str(admin.id))

        response = app.test_client().post(
            f"/api/superadmin/markets/{market.id}/products/seed-menu",
            headers={"Authorization": f"Bearer {token}"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(Product.query.filter_by(market_id=market.id).count(), 0)


if __name__ == "__main__":
    unittest.main()
