"""All sources, by the name used in config/settings.yaml."""
from mpf.sources.au_epbc import AUEPBCSource
from mpf.sources.bc_eao import BCEAOSource
from mpf.sources.ca_coastal import CACoastalSource
from mpf.sources.ceqanet import CEQAnetSource
from mpf.sources.dfo_far import DFOFARSource
from mpf.sources.dk_hoering import DKHoeringSource
from mpf.sources.dk_mst import DKMSTSource
from mpf.sources.es_boe import ESBOESource
from mpf.sources.fed_register import FedRegisterSource
from mpf.sources.fed_register_broad import FedRegisterBroadSource
from mpf.sources.fi_syke import FISykeSource
from mpf.sources.fr_eolien import FREolienSource
from mpf.sources.fr_mce import FRMCESource
from mpf.sources.gb_pins import GBPINSSource
from mpf.sources.gr_diavgeia import GRDiavgeiaSource
from mpf.sources.iaac import IAACSource
from mpf.sources.la_coastal import LACoastalSource
from mpf.sources.nl_ea import NLEASource
from mpf.sources.nl_sru import NLSRUSource
from mpf.sources.no_nve import NONVESource
from mpf.sources.noaa_ita import NOAAITASource
from mpf.sources.ns_ea import NSEASource
from mpf.sources.ny_dos import NYDOSSource
from mpf.sources.nysdec_enb import NYSDECENBSource
from mpf.sources.qc_ree import QCREESource
from mpf.sources.scot_marine import ScotMarineSource
from mpf.sources.usace_nan import USACENANSource

# Web sources. The drop folder is handled separately because it reads local files.
SOURCES = {
    "iaac": IAACSource,
    "nl_ea": NLEASource,
    "bc_eao": BCEAOSource,
    "dk_hoering": DKHoeringSource,
    "scot_marine": ScotMarineSource,
    "es_boe": ESBOESource,
    "fr_eolien": FREolienSource,
    "dfo_far": DFOFARSource,
    # US Federal Register (NOAA incidental harassment notices), shown under the hard-structure profile only.
    "fed_register": FedRegisterSource,
    # Batch 3 sources (2026-11-17), all OFF until the owner switches them on.
    "noaa_ita": NOAAITASource,
    "fed_register_broad": FedRegisterBroadSource,
    "fr_mce": FRMCESource,
    "nl_sru": NLSRUSource,
    # California Coastal Commission agendas (written permission, 2026-11-19).
    "ca_coastal": CACoastalSource,
    # Sources whose owners gave written permission in reply to the 2026-11-17 requests (owner, 2026-11-23).
    "ns_ea": NSEASource,
    "ceqanet": CEQAnetSource,
    "qc_ree": QCREESource,
    # Australia, EPBC Act Public Portal (written permission, 2026-11-24). Read with the hidden browser.
    "au_epbc": AUEPBCSource,
    # New York and Gulf candidates (owner, 2026-11-29): built and tested on a copy, OFF and not in LIVE_SOURCES
    # until the owner approves each one.
    "ny_dos": NYDOSSource,
    "la_coastal": LACoastalSource,
    # Tidal Hudson, New York Harbor and the Louisiana coast (owner, 2026-11-30: the offices said yes).
    "nysdec_enb": NYSDECENBSource,
    "usace_nan": USACENANSource,
    # England and Wales, Planning Inspectorate major projects (Open Government Licence v3.0; owner, 2026-11-30).
    "gb_pins": GBPINSSource,
    # Norway, Denmark, Finland, Greece (owner, 2026-11-30: permission reported granted, replies to be filed).
    "no_nve": NONVESource,
    "dk_mst": DKMSTSource,
    "fi_syke": FISykeSource,
    "gr_diavgeia": GRDiavgeiaSource,
}

# Live sources the scheduled GitHub run reads (the DFO test set and drop folder are local only).
LIVE_SOURCES = ["iaac", "nl_ea", "bc_eao", "dk_hoering", "scot_marine", "es_boe", "fr_eolien", "fed_register",
                "noaa_ita", "fed_register_broad", "fr_mce", "nl_sru", "ca_coastal", "ns_ea", "ceqanet", "qc_ree", "au_epbc",
                "nysdec_enb", "usace_nan", "la_coastal", "gb_pins", "no_nve", "dk_mst", "fi_syke", "gr_diavgeia"]

# A page each source must be able to reach, for `python -m mpf check-access`.
CHECK_URLS = {
    "iaac": "https://iaac-aeic.gc.ca/050/evaluations/participation/comment?culture=en-CA",
    "nl_ea": "https://www.gov.nl.ca/eccc/env-assessment/projects-list/",
    "bc_eao": "https://projects.eao.gov.bc.ca/api/public/search?dataset=CommentPeriod&pageSize=1&pageNum=0",
    "dk_hoering": "https://hoeringsportalen.dk/Syndication/HearingsFeed",
    "scot_marine": "https://marine.gov.scot/data/marine-licence-documentation",
    "es_boe": "https://www.boe.es/datosabiertos/api/boe/sumario/{date}",
    "fr_eolien": "https://www.eoliennesenmer.fr/parcs-et-projets-eoliens-en-france",
    "fed_register": "https://www.federalregister.gov/api/v1/documents.json?per_page=1",
    "ns_ea": "https://novascotia.ca/nse/ea/projects.asp",
    "ceqanet": "https://ceqanet.lci.ca.gov/Search/Recent",
    "qc_ree": "https://www.ree.environnement.gouv.qc.ca/index.asp",
    "au_epbc": "https://epbcpublicportal.environment.gov.au/all-referrals/",
    "nysdec_enb": "https://dec.ny.gov/sitemap.xml",
    "usace_nan": "https://www.nan.usace.army.mil/Missions/Regulatory/Public-Notices/",
    "la_coastal": "https://www.dce.louisiana.gov/page/coastal-management-public-notices",
    "gb_pins": "https://national-infrastructure-consenting.planninginspectorate.gov.uk/api/applications-download",
    "no_nve": "https://www.nve.no/konsesjon/konsesjonssaker/",
    "dk_mst": "https://mst.dk/sitemap.xml",
    "fi_syke": "https://www.ymparisto.fi/sitemap.xml",
    "gr_diavgeia": "https://diavgeia.gov.gr/luminapi/opendata/search/advanced?q=subject%3A%22%CE%BA%CF%85%CE%BC%CE%B1%CF%84%CE%BF%CE%B8%CF%81%CE%B1%CF%8D%CF%83%CF%84%22&size=1",
}
