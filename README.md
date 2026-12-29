# Environmental monitoring on Kubernetes

Three simulated weather stations send a reading every second through a message broker to a database and a dashboard. Switch off any part for half a minute and every reading still arrives.

[![The demo: the ingestor goes off and readings pile up in the broker; then the broker goes off and they pile up in the stations. Both times the gap in the chart fills in when the part comes back](demo/demo.gif)](https://mario-cu.github.io/kubernetes-environmental-monitoring/)

**[Open the demo](https://mario-cu.github.io/kubernetes-environmental-monitoring/)**: use the switches yourself. It replays outages recorded on a real cluster.

## Try it

You need Docker, [kind](https://kind.sigs.k8s.io), kubectl, Python 3.11 or later and make. Nothing leaves your machine.

```bash
git clone https://github.com/Mario-Cu/kubernetes-environmental-monitoring
cd kubernetes-environmental-monitoring
make up       # a local cluster with everything running
make open     # the dashboard, at http://localhost:3000
make outage   # the test below, about four minutes
make down     # delete the cluster
```

![The Grafana dashboard: temperature and humidity of three stations without gaps, and three peaks in delivery time](docs/dashboard.webp)

Five minutes in Grafana with three 30-second outages, one after another. The bottom chart shows them; the 900 readings are all there.

## How it works

```mermaid
flowchart LR
    S["Stations<br>Python, 3 pods"] -- "MQTT, QoS 1" --> M["Mosquitto<br>queue on disk"]
    M -- "MQTT, QoS 1" --> I["Ingestor<br>Python"]
    I -- HTTP --> D[("InfluxDB")]
    G["Grafana"] -- query --> D
```

Each part keeps a reading until the next one confirms it:

- **Stations** hold readings in memory while the broker is away, and send them in order when it returns. Each reading carries the time it was measured, so arriving late does not move it on the chart.
- **Mosquitto** keeps a queue for the ingestor, saved to a volume. Its default limit is 1,000 messages, less than six minutes of these stations, so the limit is raised.
- **The ingestor** acknowledges a message only after InfluxDB has written it. If it dies in between, the broker sends the message again. The station and the time identify a reading, so a second write overwrites the first.
- **Grafana** stores nothing. Its data source and dashboard come from this repository, so a new pod is identical to the old one.

## Results

`make outage` stops each part for 30 seconds and starts it again. Then it compares the log of every station with the database, reading by reading.

| Switched off | Readings taken | Arrived late | Longest wait | Lost |
|---|---:|---:|---:|---:|
| Broker | 153 | 90 | 31.0 s | **0** |
| Ingestor | 168 | 99 | 33.8 s | **0** |
| Database | 159 | 97 | 33.0 s | **0** |
| Dashboard | 171 | 0 | none | **0** |

`make delete` deletes each pod instead and lets Kubernetes replace it:

| Pod deleted | Readings taken | Arrived late | Lost | Ready again in |
|---|---:|---:|---:|---:|
| Broker | 68 | 6 | **0** | 2.8 s |
| Ingestor | 75 | 9 | **0** | 5.2 s |
| Database | 72 | 10 | **0** | 4.2 s |
| Dashboard | 81 | 0 | **0** | 7.3 s |

The test does notice losses. I ran it on a copy that sends with QoS 0, the MQTT default that the first version used: 30 seconds without the ingestor lost 102 of 166 readings, and 30 seconds without the broker lost 93 of 153.

CI repeats both tests, with a 15-second outage, on a new cluster for every change.

### What these numbers do not prove

- **It is one run of each case**, on a cluster with one node.
- **The parts are stopped in an orderly way.** A power cut could lose the last few seconds of the broker's queue, which is saved every five seconds.
- **There is one copy of each part.** Kubernetes replaces a pod that dies, but while it is away new data waits. InfluxDB 1.8 and Mosquitto have no clustering in their free versions.
- **A station that restarts while the broker is away** loses the readings in its memory.

## Security

It is made to run on your own machine. The dashboard is read-only, with no accounts, and the broker and the database have no passwords. Network policies let in only the pods that need them, and no service is exposed outside the cluster. Containers run without root and without extra privileges. Before opening any of it to a network, add TLS and credentials.

## Repository

```
demo/      the web demo (static files) and its recordings
k8s/       the manifests, one folder per service, applied with Kustomize
scripts/   the outage test and the GIF recorder
src/       the stations and the ingestor
tests/     unit tests, and checks on the manifests and the published numbers
```

`make check` runs the linter, the type checker and the tests.

## Use it on another cluster

Build the image, load it into the cluster or push it to your registry, and set its name in `k8s/kustomization.yaml`:

```yaml
images:
  - name: envmon
    newName: registry.example.com/envmon
    newTag: "1.0"
```

Then run `kubectl apply -k k8s`. The cluster needs a default storage class. To use real sensors, publish the same JSON to `environment/<station>/reading` and delete `k8s/stations.yaml`.

## Licence and credits

MIT. The demo uses the [Familjen Grotesk](https://github.com/Familjen-Sthlm/Familjen-Grotesk) typeface (SIL Open Font License).

Mario Cobreros del Caz built the original system as coursework for a master's in computer engineering: the simulated sensor, the ingestor, the manifests for Mosquitto, InfluxDB and Grafana, and the dashboard. There, the sensor and the ingestor ran outside the cluster. This repository moves everything inside, adds the delivery guarantees, the outage test and the web demo.
