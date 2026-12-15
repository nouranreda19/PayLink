
import os

from app.integrations.billers.aquaco import AquaCoAdapter
from app.integrations.billers.dummy import DummyBillerAdapter
from app.integrations.billers.electroco import ElectroCoAdapter
from app.integrations.billers.electroco_v2 import ElectroCoV2Adapter
from app.integrations.billers.topupnet import TopUpNetAdapter
from app.shared.ports.biller_port import BillerPort


class BillerFactory:
    """Creates the correct adapter based on biller code and API version."""

    @staticmethod
    def create(biller_code: str) -> BillerPort:
        biller_code = biller_code.strip().upper()

        if biller_code == "ELECTRO_CO":
            api_version = os.getenv("ELECTROCO_API_VERSION", "1").strip()

            if api_version == "1":
                return ElectroCoAdapter()

            if api_version == "2":
                return ElectroCoV2Adapter()

            raise ValueError(
                f"Unsupported ElectroCo API version: {api_version}"
            )

        if biller_code == "AQUA_CO":
            return AquaCoAdapter()

        if biller_code == "TOPUP_NET":
            return TopUpNetAdapter()

        if biller_code == "DUMMY_CO":
            return DummyBillerAdapter()

        raise ValueError(f"Unsupported biller: {biller_code}")
