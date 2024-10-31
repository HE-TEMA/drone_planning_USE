# FireFlies: Drone_Planning
UAV path planner for search & rescue and catastrophe surveillance

## Docker setup
### Building
Build image with:
```
docker build -t drone_planning .
```

### Running
The simplest command to run the image once built is:
```
docker run -p 8080:PORT \
    -e MINIO_ACCESS_KEY=... \
    -e MINIO_SECRET_KEY=... \
    -e PUBLIC_IP=... \
    -e APPLICATION_ROOT=... \
    -e NOTIFY_ENDPOINT=... \
drone_planning
```

Where `PORT` is the host machine port to bind the webserver to.

The URL used for the component is the following one:
```
http[s]://<PUBLIC_IP>/<APPLICATION_ROOT>/<NOTIFY_ENDPOINT>/
```
To change the `PUBLIC_IP`, `APPLICATION_ROOT` and `NOTIFY_ENDPOINT` values, pass them as environment variables.

Here's an example:
```
http[s]://orion.tema.digital-enabler.eng.it:4034/pdm04/notify/
```
This would require `PUBLIC_IP=orion.tema.digital-enabler.eng.it:4034`, `APPLICATION_ROOT=pdm04` & `NOTIFY_ENDPOINT=notify`.

----

All environment variables available:

- (**required**) **MINIO_ACCESS_KEY**: Access key of the MinIO database.
- (**required**) **MINIO_SECRET_KEY**: Secret key of the MinIO database.
- (**required**) **PUBLIC_IP**: The public domain or IP address of the machine. May include its port.
- **APPLICATION_ROOT**: Root URL used by the component webserver. If empty, the application will use `/` as its root. Default value: (empty)
- **NOTIFY_ENDPOINT**: URL component used for the subscription notification. Default value: `notify`
- **BROKER_URL**: URL of the context broker. Default value: `https://orion.tema.digital-enabler.eng.it`
- **ENTITY_ID**: ID of our entity. Default value: `urn:ngsi-ld:tema:USE:PDM04:UAVTrajectory`
- **ENTITY_TYPE**: Type of our entity. Default value: `UAVTrajectory`
- **SUBSCRIPTION_ID**: ID of the subscription created in the Context Broker. Default value: `subscription:urn:ngsi-ld:tema:USE:PDM04:UAVTrajectory`
- **MINIO_ENDPOINT**: URL of the MinIO database to use for uploading/downloading data. Default value: `storage.tema.digital-enabler.eng.it:443`
- **BUCKET_NAME**: Name of the MinIO bucket used to upload files to. Default values: `naples`

Required environment variable names are printed if they are missing. 

## Behavior
As of now, the planning algorithm is not finished and the component only outputs a test json file to MinIO, updating the linked entity in the process. Once the image starts running, the component checks if an alert or a Maps4Flood/Maps4Fire entity is present in the context broker and computes the planning with the last updated entity (currently no real planning is done). If our entity and/or Context Broker suscription do not exist, the component automatically creates them.

Once this is done, a web server is started and the component starts to listen for Maps4Flood/Maps4Fire update notifications sent by the Context Broker. When an update is received, the program computes a new plan with the updated information, uploading it onto the MinIO database.


