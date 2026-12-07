from app.shared.ports.biller_port import BillerPort
from app.integrations.billers.electroco import ElectroCoAdapter


class BillerFactory:
    @staticmethod
    def create(biller_code: str) -> BillerPort:
        """
        Return the correct adapter based on the biller code.
        """

        biller_code = biller_code.strip().upper()

        if biller_code == "ELECTRO_CO":
            return ElectroCoAdapter()

        raise ValueError(f"Unsupported biller: {biller_code}")
