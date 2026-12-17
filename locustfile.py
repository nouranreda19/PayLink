
from uuid import uuid4

from locust import HttpUser, constant_throughput, task


class BillerLoadTest(HttpUser):
    host = "http://localhost:8001"

    wait_time = constant_throughput(5)

    @task(1)
    def electroco_payment(self):
        payment_ref = f"LOAD-ECO-{uuid4().hex}"

        with self.client.post(
            "/pay",
            json={
                "payment_ref": payment_ref,
                "meter_number": "123456789",
                "amount": 100
            },
            name="ElectroCo /pay",
            catch_response=True
        ) as response:
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}")
            elif response.json().get("status") != "CONFIRMED":
                response.failure("Payment not confirmed")

    @task(1)
    def aquaco_payment(self):
        payment_ref = f"LOAD-AQUA-{uuid4().hex}"

        soap_body = f"""<?xml version="1.0" encoding="UTF-8"?>
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">
  <soap:Body>
    <PayBill xmlns="http://aquaco.paylink.local/soap">
      <paymentReference>{payment_ref}</paymentReference>
      <accountNumber>123456789</accountNumber>
      <amount>100</amount>
    </PayBill>
  </soap:Body>
</soap:Envelope>"""

        with self.client.post(
            "http://localhost:8002/soap",
            data=soap_body,
            headers={"Content-Type": "text/xml"},
            name="AquaCo SOAP /PayBill",
            catch_response=True
        ) as response:
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}")
            elif "CONFIRMED" not in response.text:
                response.failure("Payment not confirmed")

    @task(1)
    def topupnet_payment(self):
        payment_ref = f"LOAD-TOPUP-{uuid4().hex}"

        with self.client.post(
            "http://localhost:8003/topup",
            json={
                "payment_ref": payment_ref,
                "phone_number": "01012345678",
                "amount": 100,
                "callback_url": "http://127.0.0.1:8000/health"
            },
            name="TopUpNet /topup (accepted)",
            catch_response=True
        ) as response:
            if response.status_code != 200:
                response.failure(f"HTTP {response.status_code}")
            elif response.json().get("status", "").lower() != "accepted":
                response.failure("TopUpNet did not accept payment")
