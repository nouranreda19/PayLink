
# Import the adapters for the supported billers.
from app.integrations.billers.aquaco import AquaCoAdapter
from app.integrations.billers.electroco import ElectroCoAdapter
from app.integrations.billers.topupnet import TopUpNetAdapter

# Import the shared interface.
from app.shared.ports.biller_port import BillerPort


class BillerFactory:
    """
    Creates the correct adapter based on the biller code.
    """

    @staticmethod
    def create(biller_code: str) -> BillerPort:
        # Normalize the code to avoid lowercase or whitespace issues.
        biller_code = biller_code.strip().upper()

        # Select the ElectroCo REST adapter.
        if biller_code == "ELECTRO_CO":
            return ElectroCoAdapter()

        # Select the AquaCo SOAP adapter.
        if biller_code == "AQUA_CO":
            return AquaCoAdapter()
        
         # Select the TopUpNet REST adapter.
        if biller_code == "TOPUP_NET":
            return TopUpNetAdapter()

        # Reject unsupported billers.
        raise ValueError(f"Unsupported biller: {biller_code}")
