# FireFlies: Drone_Planning
UAV path planner for search & rescue and catastrophe surveillance

## For Docker
Build image with:
```
docker build -t drone_planning .
```

Needed environment variables are printed if they are not given. 

This are the optional variables:

- **HOST**: The host address for the application is `localhost` by default.
- **PORT**: The port on which the application listens is `8080` by default.
- **BROKER_URL**: Default is `https://orion.tema.digital-enabler.eng.it`.
- **ENTITY_ID**: urn:ngsi-ld:tema:USE:PDM04:UAVTrajectory
- **ENTITY_TYPE**: UAVTrajectory
- **SUBSCRIPTION_ID**: subscription:urn:ngsi-ld:tema:USE:PDM04:UAVTrajectory
- **MINIO_URL**: https://storage.tema.digital-enabler.eng.it:443/naples/fireflies-uav-trajectories
- **MINIO_ENDPOINT**: storage.tema.digital-enabler.eng.it:443
- **BUCKET_NAME**: naples


and this are the requiered variables:
- **MINIO_ACCESS_KEY**
- **MINIO_SECRET_KEY**
- **NOTIFY_ENDPOINT**: URL for the subscription notification. Must include the "/notify"

The simplest command to run the image once built is:
```
docker run -p {p1}:{p2} \
    -e MINIO_ACCESS_KEY={value1} \
    -e MINIO_SECRET_KEY={value2} \
    -e NOTIFY_ENDPOINT={value3} \
drone_planning
```
To avoid using the docker virtual network interface and to use the physical of your PC/machine use:
```
docker run --network host \
    -e MINIO_ACCESS_KEY={value1} \
    -e MINIO_SECRET_KEY={value2} \
    -e NOTIFY_ENDPOINT={value3} \
drone_planning
```
where {} must be substituted with the corresponding values. Optional variables can be updated using the same process.

## Testing
As of now, the planning algorithm is not finished and the component only outputs a test json file to MinIO and updates the corresponding entity. Once the image starts running, the component checks if an alert or a Maps4Flood/Maps4Fire entity is present in the context broker and computes the planning with the last updated entity (currently no real planning is done). If our entity and required suscriptions do not exist, the component automatically creates them.

Once this is done, a WebAPI is exposed and the component starts to listen for notifications for either Maps4Flood or Maps4Fire. If any of them is updated, it computes a new plan with the updated information.
The WebAPI also provides the current status of the component via json if a request or a regular access is done to the root direction of the HOST direction, which is "localhost" by default.


