import random
import time
import paho.mqtt.client as mqtt

BROKER_ADDRESS = "broker.hivemq.com"
PORT = 1883
CLIENT_ID = "MPB_Publisher_Test_" + str(random.randint(1000, 9999))
USERNAME = "mqtt_user"
PASSWORD = "YOUR_BROKER_PASSWORD"
TOPIC_TEMP = "home/test/temp"


def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print("Connected to MQTT broker.")
    else:
        print(f"Connection failed, error code: {rc}")


def on_publish(client, userdata, mid):
    print(f"Message (mid={mid}) published.")


client = mqtt.Client(client_id=CLIENT_ID, protocol=mqtt.MQTTv311)
client.on_connect = on_connect
client.on_publish = on_publish

print(f"Connecting to {BROKER_ADDRESS}:{PORT}...")
client.connect(BROKER_ADDRESS, PORT, 60)
client.loop_start()

try:
    for i in range(3):
        payload = f'{{"temp": {25 + i}}}'
        client.publish(TOPIC_TEMP, payload, qos=1)
        time.sleep(1)
finally:
    client.loop_stop()
    client.disconnect()
