"""Test de charge : 100 demandes de prix simultanées sur l'API.

    pip install -r requirements-load.txt
    python run_api.py                      (dans un autre terminal)
    locust -f load_tests/locustfile.py --host http://127.0.0.1:8000 --users 100 --spawn-rate 20 --run-time 1m --headless

Critère de réussite retenu : 0 % d'erreurs serveur (5xx) et 95e centile du temps de réponse < 2 s
en mode snapshot.
"""
import random

from locust import HttpUser, between, task

QUERIES = ["wireless earbuds", "yoga mat", "Ninja air fryer", "Stanley tumbler 40 oz", "dog bed", "office chair",
           "bluetooth speaker", "LEGO Star Wars", "phone case", "coffee maker"]
PERSONAS = ["fast_sale", "max_profit", "optimizer"]


class Seller(HttpUser):
    wait_time = between(0.5, 2)

    @task(5)
    def recommend(self):
        body = {"description": random.choice(QUERIES), "persona": random.choice(PERSONAS),
                "condition": random.choice(["new", "new", "used"])}
        with self.client.post("/recommend-price", json=body, catch_response=True) as response:
            # 422 = pas assez de données pour ce produit : réponse métier normale, pas une panne
            if response.status_code in (200, 422):
                response.success()
            else:
                response.failure(f"HTTP {response.status_code}")

    @task(1)
    def health(self):
        self.client.get("/health")
