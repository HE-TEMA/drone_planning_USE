# import requests
# import logging
# import json
#
# class NGSILDClient:
#     def __init__(self, broker_url: str, entity_id: str):
#         self.__broker_url = broker_url.rstrip('/')
#         self.__entity_id = entity_id
#         self.__logger = logging.getLogger()
#
#     def check_entity_exists(self, entity_id: str):
#         url_ = f'{self.__broker_url}/ngsi-ld/v1/entities/{entity_id}'
#         headers = {'Accept': 'application/ld+json'}
#
#         response = requests.get(url_, headers=headers)
#         if response.status_code == 200:
#             self.__logger.debug(f'Entity {entity_id} exists.')
#             return True
#         elif response.status_code == 404:
#             self.__logger.debug(f'Entity {entity_id} does not exist.')
#             return False
#         else:
#             self.__logger.error(f'Error checking entity existence: {response.status_code} - {response.text}')
#             raise Exception("Entity existence check failed")
#
#     def get_entities_by_type(self, entity_type: str):
#         query_url = f"{self.__broker_url}/ngsi-ld/v1/entities?type={entity_type}"
#         try:
#             response_ = requests.get(query_url, headers={"Accept": "application/ld+json"})
#             response_.raise_for_status()  # Raise HTTPError for bad responses (4xx or 5xx)
#             return response_.json()
#         except requests.exceptions.HTTPError as http_err:
#             self.__logger.error(f"HTTP error occurred while retrieving entities of type {entity_type}: {http_err}")
#         except requests.exceptions.RequestException as req_err:
#             self.__logger.error(f"Request error occurred while retrieving entities of type {entity_type}: {req_err}")
#         except Exception as err:
#             self.__logger.error(f"An error occurred while retrieving entities of type {entity_type}: {err}")
#         return []
#
#     def create_entity(self, json):
#         url = f'{self.__broker_url}/ngsi-ld/v1/entities/'
#
#         headers = {
#             'Content-Type': 'application/ld+json',
#             'Accept': 'application/ld+json'
#         }
#
#         response = requests.post(url, json=json, headers=headers)
#
#         if response.status_code == 201:
#             self.__logger.info(f"Entity {self.__entity_id} created successfully.")
#         elif response.status_code == 409:
#             self.__logger.info(f"Entity {self.__entity_id} already exists.")
#         else:
#             self.__logger.error(f"Failed to create entity: {response.status_code} - {response.text}")
#
#     def update_entity(self, json_):
#         url = f'{self.__broker_url}/ngsi-ld/v1/entities/{self.__entity_id}/attrs'
#
#         headers = {
#             'Content-Type': 'application/ld+json',
#             'Accept': 'application/ld+json'
#         }
#
#         response = requests.patch(url, json=json_, headers=headers)
#
#         if response.status_code == 204:
#             self.__logger.info(f"Entity {self.__entity_id} updated successfully.")
#         else:
#             self.__logger.error(f"Failed to update entity: {response.status_code} - {response.text}")
#
#     def check_subscription_exists(self, subscription_id: str):
#         headers = {
#             'Content-Type': 'application/ld+json',
#             'Accept': 'application/ld+json'
#         }
#
#         url = f"{self.__broker_url}/ngsi-ld/v1/subscriptions/{subscription_id}"
#         response = requests.get(url, headers=headers)
#
#         if response.status_code == 200:
#             return True
#         elif response.status_code == 404:
#             return False
#         else:
#             self.__logger.error(f"Error checking subscription existence. Status code: {response.status_code}")
#             self.__logger.error(response.text)
#
#
#     def create_subscription(self, subscription_id: str, types: list[str], endpoint: str):
#         headers = {
#             "Content-Type": "application/ld+json",
#             "Accept": "application/ld+json"
#         }
#
#         subscription_payload = {
#             "type": "Subscription",
#             "id": subscription_id,
#             "entities": list(map(lambda t: {"type": t}, types)),
#             "watchedAttributes": [
#                 "creationDate",
#                 "filename"
#             ],
#             "notification": {
#                 "attributes": [
#                     "filename",
#                     "bucket"
#                 ],
#                 "endpoint": {
#                     "uri": endpoint,
#                     "accept": "application/json"
#                 }
#             },
#             "throttling": 1,
#             "@context": [
#                 "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld"
#             ]
#         }
#
#         subscription_url = f"{self.__broker_url}/ngsi-ld/v1/subscriptions"
#
#         # Perform the POST request to create the subscription
#         response = requests.post(subscription_url, headers=headers, data=json.dumps(subscription_payload))
#
#         # Check the response
#         if response.status_code == 201:
#             self.__logger.info(f"Subscription created successfully for {types} with ID {subscription_id}.")
#         else:
#             self.__logger.error(f"Failed to create subscription. Status code: {response.status_code}")
#             self.__logger.error(response.text)
#             response.raise_for_status()
#
#     def update_subscription(self, subscription_id: str, types: list[str], endpoint: str):
#         headers = {
#             "Content-Type": "application/ld+json",
#             "Accept": "application/ld+json"
#         }
#
#         subscription_payload = {
#             "type": "Subscription",
#             "id": subscription_id,
#             "entities": list(map(lambda t: {"type": t}, types)),
#             "watchedAttributes": [
#                 "creationDate",
#                 "filename"
#             ],
#             "notification": {
#                 "attributes": [
#                     "filename",
#                     "bucket"
#                 ],
#                 "endpoint": {
#                     "uri": endpoint,
#                     "accept": "application/json"
#                 }
#             },
#             "throttling": 1,
#             "@context": [
#                 "https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld"
#             ]
#         }
#
#         subscription_url = f"{self.__broker_url}/ngsi-ld/v1/subscriptions/{subscription_id}"
#
#         # Perform the POST request to create the subscription
#         response = requests.patch(subscription_url, headers=headers, data=json.dumps(subscription_payload))
#
#         # Check the response
#         if response.status_code == 204:
#             self.__logger.info(f"Subscription with ID {subscription_id} updated successfully.")
#         else:
#             self.__logger.error(f"Failed to update subscription. Status code: {response.status_code}")
#             self.__logger.error(response.text)
#             response.raise_for_status()
#
#     def create_or_update_subscription(self, subscription_id: str, types: list[str], endpoint: str):
#         if self.check_subscription_exists(subscription_id):
#             self.update_subscription(subscription_id, types, endpoint)
#         else:
#             self.create_subscription(subscription_id, types, endpoint)

# in tema/ngsi_ld_client.py
import requests
import logging
import json
from typing import List, Dict, Optional

NOTIFICATION_ATTRIBUTES = [
    "filename",
    "bucket",
    "bm_id",
    "uav",
    "common_base",
    "commonBase",
    "base",
    "uav_base",
    "uavBase",
    "launch_point",
    "launchPoint",
    "base_lon",
    "base_lat",
    "baseLon",
    "baseLat",
    "multi_uav",
    "multiUav",
    "multi_uav_enabled",
    "multiUavEnabled",
    "use_multi_uav",
    "useMultiUav",
    "uav_count",
    "uavCount",
    "number_of_uavs",
    "numberOfUavs",
    "sweep",
    "sweep_m",
    "sweepM",
    "sweep_distance_m",
    "sweepDistanceM",
    "sent",
    "area",
    "location",
]

WATCHED_ATTRIBUTES = [
    "creationDate",
    "filename",
    "bm_id",
    "sent",
    "uav",
    "common_base",
    "commonBase",
    "base",
    "uav_base",
    "uavBase",
    "launch_point",
    "launchPoint",
    "multi_uav",
    "multiUav",
    "sweep",
    "sweep_m",
    "sweepM",
]

class NGSILDClient:
    def __init__(self, broker_url: str, entity_id: str):
        self.__broker_url = broker_url.rstrip('/')
        self.__entity_id = entity_id
        self.__logger = logging.getLogger()
        # handy shared headers (some code in main.py referenced HEADERS)
        self.HEADERS = {'Accept': 'application/ld+json'}

    def check_entity_exists(self, entity_id: str):
        url_ = f'{self.__broker_url}/ngsi-ld/v1/entities/{entity_id}'
        response = requests.get(url_, headers=self.HEADERS, timeout=30)
        if response.status_code == 200:
            self.__logger.debug(f'Entity {entity_id} exists.')
            return True
        elif response.status_code == 404:
            self.__logger.debug(f'Entity {entity_id} does not exist.')
            return False
        else:
            self.__logger.error(f'Error checking entity existence: {response.status_code} - {response.text}')
            raise Exception("Entity existence check failed")

    def get_entities_by_type(self, entity_type: str, limit: int = 500, attrs: Optional[str] = None) -> List[Dict]:
        """
        Fetch ALL entities of a given type by paging through results.
        - limit: page size (broker often caps at 1000; 500 is safe)
        - attrs: optional comma-separated attribute names to reduce payload
        """
        base_url = f"{self.__broker_url}/ngsi-ld/v1/entities"
        params = {
            "type": entity_type,
            "limit": limit,
            "offset": 0,
            "options": "count",  # ask broker to include NGSILD-Results-Count
        }
        if attrs:
            params["attrs"] = attrs

        all_items: List[Dict] = []
        while True:
            r = requests.get(base_url, headers=self.HEADERS, params=params, timeout=60)
            r.raise_for_status()
            chunk = r.json()
            all_items.extend(chunk)

            got = len(chunk)
            # stop if last page (short read) or nothing returned
            if got < params["limit"]:
                break
            params["offset"] += got

        return all_items

    def create_entity(self, json_obj):
        url = f'{self.__broker_url}/ngsi-ld/v1/entities/'
        headers = {'Content-Type': 'application/ld+json', 'Accept': 'application/ld+json'}
        response = requests.post(url, json=json_obj, headers=headers, timeout=60)
        if response.status_code == 201:
            self.__logger.info(f"Entity {self.__entity_id} created successfully.")
        elif response.status_code == 409:
            self.__logger.info(f"Entity {self.__entity_id} already exists.")
        else:
            self.__logger.error(f"Failed to create entity: {response.status_code} - {response.text}")

    def update_entity(self, json_):
        url = f'{self.__broker_url}/ngsi-ld/v1/entities/{self.__entity_id}/attrs'
        headers = {'Content-Type': 'application/ld+json', 'Accept': 'application/ld+json'}
        response = requests.patch(url, json=json_, headers=headers, timeout=60)
        if response.status_code == 204:
            self.__logger.info(f"Entity {self.__entity_id} updated successfully.")
        else:
            self.__logger.error(f"Failed to update entity: {response.status_code} - {response.text}")

    def check_subscription_exists(self, subscription_id: str):
        headers = {'Content-Type': 'application/ld+json', 'Accept': 'application/ld+json'}
        url = f"{self.__broker_url}/ngsi-ld/v1/subscriptions/{subscription_id}"
        response = requests.get(url, headers=headers, timeout=30)
        if response.status_code == 200:
            return True
        elif response.status_code == 404:
            return False
        else:
            self.__logger.error(f"Error checking subscription existence. Status code: {response.status_code}")
            self.__logger.error(response.text)

    def create_subscription(self, subscription_id: str, types: list[str], endpoint: str):
        headers = {'Content-Type': 'application/ld+json', 'Accept': 'application/ld+json'}
        subscription_payload = {
            "type": "Subscription",
            "id": subscription_id,
            "entities": [{"type": t} for t in types],
            "watchedAttributes": WATCHED_ATTRIBUTES,
            "notification": {
                "attributes": NOTIFICATION_ATTRIBUTES,
                "endpoint": {"uri": endpoint, "accept": "application/json"}
            },
            "throttling": 1,
            "@context": ["https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld"]
        }
        subscription_url = f"{self.__broker_url}/ngsi-ld/v1/subscriptions"
        response = requests.post(subscription_url, headers=headers, data=json.dumps(subscription_payload), timeout=60)
        if response.status_code == 201:
            self.__logger.info(f"Subscription created successfully for {types} with ID {subscription_id}.")
        else:
            self.__logger.error(f"Failed to create subscription. Status code: {response.status_code}")
            self.__logger.error(response.text)
            response.raise_for_status()

    def update_subscription(self, subscription_id: str, types: list[str], endpoint: str):
        headers = {'Content-Type': 'application/ld+json', 'Accept': 'application/ld+json'}
        subscription_payload = {
            "type": "Subscription",
            "id": subscription_id,
            "entities": [{"type": t} for t in types],
            "watchedAttributes": WATCHED_ATTRIBUTES,
            "notification": {
                "attributes": NOTIFICATION_ATTRIBUTES,
                "endpoint": {"uri": endpoint, "accept": "application/json"}
            },
            "throttling": 1,
            "@context": ["https://uri.etsi.org/ngsi-ld/v1/ngsi-ld-core-context.jsonld"]
        }
        subscription_url = f"{self.__broker_url}/ngsi-ld/v1/subscriptions/{subscription_id}"
        response = requests.patch(subscription_url, headers=headers, data=json.dumps(subscription_payload), timeout=60)
        if response.status_code == 204:
            self.__logger.info(f"Subscription with ID {subscription_id} updated successfully.")
        else:
            self.__logger.error(f"Failed to update subscription. Status code: {response.status_code}")
            self.__logger.error(response.text)
            response.raise_for_status()

    def create_or_update_subscription(self, subscription_id: str, types: list[str], endpoint: str):
        if self.check_subscription_exists(subscription_id):
            self.update_subscription(subscription_id, types, endpoint)
        else:
            self.create_subscription(subscription_id, types, endpoint)
