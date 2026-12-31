from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from django.urls import reverse

from utils import save_erro_log
from .services.balance_calc import _cleanup_report_files, _payment_history_summary


class BalanceClosingErrorHandlingTests(SimpleTestCase):
	def test_error_log_returns_created_log_ids(self):
		try:
			raise OSError('disk unavailable')
		except OSError as exception:
			failure = exception

		with patch('utils.save_log', return_value=42) as save_log:
			log_ids = save_erro_log(
				SimpleNamespace(),
				{'pdf_out.write': failure},
			)

		self.assertEqual(log_ids, [42])
		save_log.assert_called_once()

	def test_failed_close_removes_only_its_temporary_report_files(self):
		with TemporaryDirectory() as directory:
			working_path = Path(directory) / '.closing-abc.pdf'
			intermediate_path = Path(directory) / '.closing-abc.signed_0.pdf'
			unrelated_path = Path(directory) / 'existing-report.pdf'
			for path in (working_path, intermediate_path, unrelated_path):
				path.write_bytes(b'pdf')

			errors = _cleanup_report_files(working_path)

			self.assertEqual(errors, {})
			self.assertFalse(working_path.exists())
			self.assertFalse(intermediate_path.exists())
			self.assertTrue(unrelated_path.exists())


class PaymentHistorySummaryTests(SimpleTestCase):
	def test_payments_page_route_and_product_link_route_exist(self):
		self.assertEqual(
			reverse('balance:balance_my', kwargs={'usuario': 'associate-uuid'}),
			'/balance/balance-my/associate-uuid/',
		)
		self.assertEqual(
			reverse('products:product_my_list', kwargs={'UUID': 'associate-uuid'}),
			'/products/product-my-list/associate-uuid/',
		)

	def test_positive_balance_and_receipts_are_summarized(self):
		rows = [
			{'date': date(2026, 9, 1), 'paid': Decimal('150.00'), 'debit': Decimal('100.00'), 'received': Decimal('20.00')},
		]

		result = _payment_history_summary(rows, date(2026, 10, 2))

		self.assertEqual(result['balance'], Decimal('50.00'))
		self.assertEqual(result['total_received'], Decimal('20.00'))
		self.assertEqual(result['next_payment'], None)

		with_upcoming = _payment_history_summary(
			rows + [
				{'date': date(2026, 10, 15), 'paid': Decimal('0.00'), 'debit': Decimal('40.00'), 'received': Decimal('0.00')},
				{'date': date(2026, 10, 28), 'paid': Decimal('0.00'), 'debit': Decimal('25.00'), 'received': Decimal('0.00')},
				{'date': date(2026, 11, 15), 'paid': Decimal('0.00'), 'debit': Decimal('60.00'), 'received': Decimal('0.00')},
			],
			date(2026, 10, 2),
		)
		self.assertEqual(with_upcoming['next_debit'], Decimal('65.00'))
		self.assertEqual(with_upcoming['next_payment'], Decimal('65'))
		self.assertEqual(with_upcoming['next_payment_month'], 'Outubro')
		self.assertEqual(with_upcoming['grand_total_paid'], Decimal('150.00'))
		self.assertEqual(with_upcoming['grand_total_debit'], Decimal('225.00'))

	def test_negative_balance_computes_fine_interest_and_next_payment(self):
		rows = [
			{'date': date(2026, 9, 1), 'paid': Decimal('40.00'), 'debit': Decimal('100.00'), 'received': Decimal('0.00')},
			{'date': date(2026, 10, 15), 'paid': Decimal('0.00'), 'debit': Decimal('50.00'), 'received': Decimal('0.00')},
		]

		result = _payment_history_summary(rows, date(2026, 10, 2))

		self.assertEqual(result['balance'], Decimal('-60.00'))
		self.assertEqual(result['overdue_days'], 31)
		self.assertEqual(result['fine'], Decimal('1.20'))
		self.assertEqual(result['interest'], Decimal('6.14'))
		self.assertEqual(result['next_payment'], Decimal('117'))
		self.assertEqual(len(result['future_rows']), 1)
