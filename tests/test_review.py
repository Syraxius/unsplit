import unittest

from qualification.review import CHECKS, CUTS, TARGETS, review, template


class SpareReports(unittest.TestCase):
    digest = "a" * 64

    def setUp(self):
        self.reports = []
        for n, cpu in enumerate(("Intel", "Intel", "AMD")):
            report = dict(template(), hardware="independent-spare", candidate_sha256=self.digest,
                          fixture=f"spare-{n}", reviewer="witness", model="other", cpu=cpu,
                          results=dict.fromkeys(CHECKS, "pass"), boots=334,
                          interruptions=dict.fromkeys(CUTS, 67), paired=dict(TARGETS, added_boot_ms=3000))
            self.reports.append(report)

    def test_only_checks_completeness(self):
        result = review(self.reports, self.digest)
        self.assertFalse(result["production_authorized"])
        self.assertFalse(result["gu604vi_report_present"])
        self.assertEqual(result["gaps"], [])
        self.assertIn("boot_campaign", review(self.reports[:2], self.digest)["gaps"])

    def test_refuse_wrong_sources(self):
        for item in (dict(cpu="unknown"), dict(hardware="vm"), dict(candidate_sha256="b"*64),
                     dict(fixture="spare-1"), dict(serial="private"), dict(boots=True)):
            with self.subTest(item=item), self.assertRaises(ValueError):
                review([dict(self.reports[0], **item), *self.reports[1:]], self.digest)

    def test_gaps_cannot_be_averaged_away(self):
        self.reports[1]["failures"] = 1
        self.reports[1]["results"]["restore"] = "fail"
        self.reports[1]["paired"].update(windows_percent=98, added_boot_ms=3001)
        for r in self.reports:
            r["interruptions"]["remove"] = 0
        self.assertEqual(set(review(self.reports, self.digest)["gaps"]),
                         {"reported_failure", "restore", "windows_percent", "added_boot_ms",
                          "interruption_campaign"})
