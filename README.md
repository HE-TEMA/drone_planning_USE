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
