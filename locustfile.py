
from uuid import uuid4

from locust import HttpUser, constant_throughput, task


class BillerLoadTest(HttpUser):
    host = "http://localhost:8001"

    # 20 users × 5 requests/second = 100 requests/second target
    wait_time = constant_throughput(5)

    def on_start(self):
        self.request_number = 0

    @task
    def test_biller_payment(self):
        self.request_number += 1
        payment_ref = f"load-{uuid4().hex}"

        if self.request_number % 2 == 0:
            # ElectroCo payment endpoint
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
                    response.failure("ElectroCo payment not confirmed")

        else:
            # AquaCo SOAP payment endpoint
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
                    response.failure("AquaCo payment not confirmed")
