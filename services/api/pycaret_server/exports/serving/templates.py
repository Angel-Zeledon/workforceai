"""Per-target deployment templates for the kit.

Plain strings with ``{{TOKEN}}`` placeholders (substituted by
``kit.render``). Angle-bracket placeholders such as ``<AWS_ACCOUNT_ID>`` are
deliberately left for the user to fill in; nothing here is a credential.
"""

from __future__ import annotations

README: dict[str, str] = {}
FILES: dict[str, dict[str, str]] = {}

README["docker"] = r"""## Deploy with Docker

```bash
docker build -t {{IMAGE_NAME}}:{{IMAGE_TAG}} .
docker run --rm -p 127.0.0.1:8080:8080 {{IMAGE_NAME}}:{{IMAGE_TAG}}
```

`127.0.0.1:` keeps the service reachable from this machine only; it has no
authentication (see Security).

In another terminal:

```bash
curl http://localhost:8080/health
curl http://localhost:8080/schema
curl -X POST http://localhost:8080/predict \
  -H "Content-Type: application/json" \
  -d @sample.json
```

`sample.json` is one real-shaped record; replace it with your own.

The same image runs unchanged on any container platform. Optional
monitoring: put `PYCARET_MONITOR_URL=<MONITOR_URL>` and
`PYCARET_MONITOR_KEY=<MONITOR_KEY>` in a `monitor.env` file (never commit it)
and add `--env-file monitor.env` to `docker run`.
"""
FILES["docker"] = {}

README["aws-ecs"] = r"""## Deploy to AWS ECS (Fargate)

Placeholders in angle brackets (`<AWS_ACCOUNT_ID>`, `<REGION>`, ...) are yours
to fill in. Nothing here contains credentials.

```bash
export AWS_REGION=<REGION>
export AWS_ACCOUNT_ID=<AWS_ACCOUNT_ID>
export ECR=$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com

# 1. Build and push to ECR
aws ecr create-repository --repository-name {{IMAGE_NAME}} --region $AWS_REGION
aws ecr get-login-password --region $AWS_REGION | docker login --username AWS --password-stdin $ECR
docker build -t $ECR/{{IMAGE_NAME}}:{{IMAGE_TAG}} .
docker push $ECR/{{IMAGE_NAME}}:{{IMAGE_TAG}}

# 2. Register the task definition (fill the placeholders in deploy/aws-ecs/task-definition.json first)
aws logs create-log-group --log-group-name /ecs/{{IMAGE_NAME}} --region $AWS_REGION
aws ecs register-task-definition --cli-input-json file://deploy/aws-ecs/task-definition.json --region $AWS_REGION

# 3. Create a cluster and service
aws ecs create-cluster --cluster-name {{IMAGE_NAME}} --region $AWS_REGION
aws ecs create-service --cluster {{IMAGE_NAME}} --service-name {{IMAGE_NAME}} \
  --task-definition {{IMAGE_NAME}} --desired-count 1 --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[<SUBNET_ID>],securityGroups=[<SECURITY_GROUP_ID>],assignPublicIp=DISABLED}" \
  --region $AWS_REGION
```

The service has no public IP (`assignPublicIp=DISABLED`; use private subnets
with a NAT gateway or ECR VPC endpoints so the task can pull the image). The
security group should allow inbound TCP 8080 only from your load balancer.
To expose it, put an Application Load Balancer in front (it can terminate TLS
and authenticate callers, for example with Cognito or OIDC), with a target
group on port 8080 and health check path `/health`, and add this to
`create-service`:

```bash
  --load-balancers targetGroupArn=<TARGET_GROUP_ARN>,containerName={{IMAGE_NAME}},containerPort=8080
```
"""
FILES["aws-ecs"] = {
    "deploy/aws-ecs/task-definition.json": r"""{
  "family": "{{IMAGE_NAME}}",
  "networkMode": "awsvpc",
  "requiresCompatibilities": ["FARGATE"],
  "cpu": "1024",
  "memory": "2048",
  "executionRoleArn": "arn:aws:iam::<AWS_ACCOUNT_ID>:role/ecsTaskExecutionRole",
  "containerDefinitions": [
    {
      "name": "{{IMAGE_NAME}}",
      "image": "<AWS_ACCOUNT_ID>.dkr.ecr.<REGION>.amazonaws.com/{{IMAGE_NAME}}:{{IMAGE_TAG}}",
      "essential": true,
      "portMappings": [{"containerPort": 8080, "protocol": "tcp"}],
      "healthCheck": {
        "command": ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)\" || exit 1"],
        "interval": 30,
        "timeout": 5,
        "retries": 3,
        "startPeriod": 30
      },
      "logConfiguration": {
        "logDriver": "awslogs",
        "options": {
          "awslogs-group": "/ecs/{{IMAGE_NAME}}",
          "awslogs-region": "<REGION>",
          "awslogs-stream-prefix": "ecs"
        }
      }
    }
  ]
}
"""
}

README["aws-sagemaker"] = r"""## Deploy to AWS SageMaker

This kit's image follows the SageMaker container contract: port 8080,
`GET /ping`, `POST /invocations` (JSON records, or CSV with a header row),
and `serve` as the start command (the `serve` script is the entrypoint).

```bash
export AWS_REGION=<REGION>
export AWS_ACCOUNT_ID=<AWS_ACCOUNT_ID>
export ECR=$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com
export ROLE_ARN=<SAGEMAKER_EXECUTION_ROLE_ARN>

# 1. Push the image
aws ecr create-repository --repository-name {{IMAGE_NAME}} --region $AWS_REGION
aws ecr get-login-password --region $AWS_REGION | docker login --username AWS --password-stdin $ECR
docker build -t $ECR/{{IMAGE_NAME}}:{{IMAGE_TAG}} .
docker push $ECR/{{IMAGE_NAME}}:{{IMAGE_TAG}}

# 2. Model, endpoint config, endpoint
aws sagemaker create-model --model-name {{IMAGE_NAME}} \
  --primary-container Image=$ECR/{{IMAGE_NAME}}:{{IMAGE_TAG}} \
  --execution-role-arn $ROLE_ARN --region $AWS_REGION
aws sagemaker create-endpoint-config --endpoint-config-name {{IMAGE_NAME}}-config \
  --production-variants VariantName=AllTraffic,ModelName={{IMAGE_NAME}},InstanceType=ml.m5.large,InitialInstanceCount=1 \
  --region $AWS_REGION
aws sagemaker create-endpoint --endpoint-name {{IMAGE_NAME}} \
  --endpoint-config-name {{IMAGE_NAME}}-config --region $AWS_REGION
aws sagemaker wait endpoint-in-service --endpoint-name {{IMAGE_NAME}} --region $AWS_REGION

# 3. Invoke
aws sagemaker-runtime invoke-endpoint --endpoint-name {{IMAGE_NAME}} \
  --content-type application/json --body fileb://deploy/aws-sagemaker/sample-request.json \
  --region $AWS_REGION out.json && cat out.json
```

The execution role needs to pull from ECR (the managed
`AmazonSageMakerFullAccess` policy covers it). Delete the endpoint when done:
`aws sagemaker delete-endpoint --endpoint-name {{IMAGE_NAME}}`.
"""
FILES["aws-sagemaker"] = {
    "deploy/aws-sagemaker/sample-request.json": "[{{SAMPLE_JSON}}]\n",
}

README["azure-containerapps"] = r"""## Deploy to Azure Container Apps

```bash
export RG=<RESOURCE_GROUP>
export LOCATION=<LOCATION>
export ACR=<ACR_NAME>            # globally unique, lowercase letters/digits

# 1. Registry and image
az group create --name $RG --location $LOCATION
az acr create --resource-group $RG --name $ACR --sku Basic --admin-enabled true
az acr build --registry $ACR --image {{IMAGE_NAME}}:{{IMAGE_TAG}} .

# Registry credentials (kept in shell variables, never written to a file)
export ACR_USERNAME=$(az acr credential show --name $ACR --query username -o tsv)
export ACR_PASSWORD=$(az acr credential show --name $ACR --query "passwords[0].value" -o tsv)

# 2. Environment and app
az containerapp env create --name {{IMAGE_NAME}}-env --resource-group $RG --location $LOCATION
az containerapp create --name {{IMAGE_NAME}} --resource-group $RG \
  --environment {{IMAGE_NAME}}-env \
  --image $ACR.azurecr.io/{{IMAGE_NAME}}:{{IMAGE_TAG}} \
  --registry-server $ACR.azurecr.io \
  --registry-username "$ACR_USERNAME" --registry-password "$ACR_PASSWORD" \
  --target-port 8080 --ingress internal \
  --min-replicas 1 --max-replicas 5 --cpu 1.0 --memory 2.0Gi
```

`--ingress internal` makes the app reachable only from inside the Container
Apps environment's virtual network, because the service has no authentication
of its own. To reach it from outside, put Azure Front Door or API Management
(with authentication) in front, or, for a short test only, switch to
`--ingress external` and remove the app afterwards.

Declarative alternative: fill the placeholders in
`deploy/azure-containerapps/containerapp.yaml` (it carries the same registry
credentials as a secret, so do not commit the filled-in file) and run
`az containerapp create --name {{IMAGE_NAME}} --resource-group $RG --yaml deploy/azure-containerapps/containerapp.yaml`.
"""
FILES["azure-containerapps"] = {
    "deploy/azure-containerapps/containerapp.yaml": r"""# Fill in the placeholders (do not commit the result: it holds a registry
# password), then:
#   az containerapp create --name {{IMAGE_NAME}} --resource-group <RESOURCE_GROUP> --yaml deploy/azure-containerapps/containerapp.yaml
location: <LOCATION>
properties:
  managedEnvironmentId: /subscriptions/<SUBSCRIPTION_ID>/resourceGroups/<RESOURCE_GROUP>/providers/Microsoft.App/managedEnvironments/{{IMAGE_NAME}}-env
  configuration:
    ingress:
      external: false
      targetPort: 8080
    secrets:
      - name: acr-password
        value: <ACR_PASSWORD>
    registries:
      - server: <ACR_NAME>.azurecr.io
        username: <ACR_USERNAME>
        passwordSecretRef: acr-password
  template:
    containers:
      - name: {{IMAGE_NAME}}
        image: <ACR_NAME>.azurecr.io/{{IMAGE_NAME}}:{{IMAGE_TAG}}
        resources:
          cpu: 1.0
          memory: 2Gi
        probes:
          - type: Liveness
            httpGet:
              path: /health
              port: 8080
          - type: Readiness
            httpGet:
              path: /health
              port: 8080
    scale:
      minReplicas: 1
      maxReplicas: 5
"""
}

README["gcp-cloudrun"] = r"""## Deploy to Google Cloud Run

```bash
export PROJECT_ID=<PROJECT_ID>
export REGION=<REGION>
export REPO=<ARTIFACT_REGISTRY_REPO>
export IMAGE=$REGION-docker.pkg.dev/$PROJECT_ID/$REPO/{{IMAGE_NAME}}:{{IMAGE_TAG}}

# 1. Artifact Registry + image
gcloud artifacts repositories create $REPO --repository-format=docker --location=$REGION --project=$PROJECT_ID
gcloud auth configure-docker $REGION-docker.pkg.dev
docker build -t $IMAGE .
docker push $IMAGE

# 2. Deploy
gcloud run deploy {{IMAGE_NAME}} --image $IMAGE --region $REGION --project $PROJECT_ID \
  --port 8080 --memory 2Gi --cpu 1 --min-instances 0 --max-instances 5 \
  --no-allow-unauthenticated
```

`--no-allow-unauthenticated` keeps the service private; call it with
`curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" <SERVICE_URL>/health`.
Use `--allow-unauthenticated` only if the model should be public.

Declarative alternative: fill the placeholders in
`deploy/gcp-cloudrun/service.yaml` and run
`gcloud run services replace deploy/gcp-cloudrun/service.yaml --region $REGION`.
"""
FILES["gcp-cloudrun"] = {
    "deploy/gcp-cloudrun/service.yaml": r"""# Fill in the placeholders, then:
#   gcloud run services replace deploy/gcp-cloudrun/service.yaml --region <REGION>
apiVersion: serving.knative.dev/v1
kind: Service
metadata:
  name: {{IMAGE_NAME}}
spec:
  template:
    metadata:
      annotations:
        autoscaling.knative.dev/minScale: "0"
        autoscaling.knative.dev/maxScale: "5"
    spec:
      containerConcurrency: 20
      containers:
        - image: <REGION>-docker.pkg.dev/<PROJECT_ID>/<ARTIFACT_REGISTRY_REPO>/{{IMAGE_NAME}}:{{IMAGE_TAG}}
          ports:
            - containerPort: 8080
          resources:
            limits:
              cpu: "1"
              memory: 2Gi
          startupProbe:
            httpGet:
              path: /health
            periodSeconds: 5
            failureThreshold: 12
          livenessProbe:
            httpGet:
              path: /health
"""
}

README["kubernetes"] = r"""## Deploy to Kubernetes

```bash
export IMAGE=<REGISTRY>/{{IMAGE_NAME}}:{{IMAGE_TAG}}

docker build -t $IMAGE .
docker push $IMAGE

# deployment.yaml refers to ${IMAGE}; envsubst fills it in (no sed needed)
envsubst < deploy/kubernetes/deployment.yaml | kubectl apply -f -
kubectl apply -f deploy/kubernetes/service.yaml -f deploy/kubernetes/hpa.yaml
# Later releases: kubectl set image deployment/{{IMAGE_NAME}} model=<REGISTRY>/{{IMAGE_NAME}}:<NEW_TAG>
kubectl rollout status deployment/{{IMAGE_NAME}}

# Try it locally
kubectl port-forward svc/{{IMAGE_NAME}} 8080:80
curl http://localhost:8080/health
```

The Service is `ClusterIP` (cluster-internal) because the model has no
authentication. The Deployment has readiness and liveness probes on
`/health`, CPU/memory requests and limits, and a hardened security context
(non-root, read-only root filesystem, no privilege escalation, all
capabilities dropped, seccomp `RuntimeDefault`). `hpa.yaml` scales 2-10
replicas at 70% CPU (needs metrics-server).
`deploy/kubernetes/ingress.example.yaml` is an OPTIONAL Ingress example: only
apply it behind an ingress that authenticates callers (set the host and
ingress class first).
"""
FILES["kubernetes"] = {
    "deploy/kubernetes/deployment.yaml": r"""apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{IMAGE_NAME}}
  labels:
    app: {{IMAGE_NAME}}
spec:
  replicas: 2
  selector:
    matchLabels:
      app: {{IMAGE_NAME}}
  template:
    metadata:
      labels:
        app: {{IMAGE_NAME}}
    spec:
      securityContext:
        runAsNonRoot: true
        runAsUser: 10001
        seccompProfile:
          type: RuntimeDefault
      containers:
        - name: model
          image: ${IMAGE}
          imagePullPolicy: IfNotPresent
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
          volumeMounts:
            - name: tmp
              mountPath: /tmp
          ports:
            - containerPort: 8080
          resources:
            requests:
              cpu: 250m
              memory: 512Mi
            limits:
              cpu: "1"
              memory: 2Gi
          readinessProbe:
            httpGet:
              path: /health
              port: 8080
            initialDelaySeconds: 5
            periodSeconds: 10
          livenessProbe:
            httpGet:
              path: /health
              port: 8080
            initialDelaySeconds: 20
            periodSeconds: 20
      volumes:
        - name: tmp
          emptyDir: {}
""",
    "deploy/kubernetes/service.yaml": r"""apiVersion: v1
kind: Service
metadata:
  name: {{IMAGE_NAME}}
spec:
  type: ClusterIP
  selector:
    app: {{IMAGE_NAME}}
  ports:
    - port: 80
      targetPort: 8080
""",
    "deploy/kubernetes/hpa.yaml": r"""apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: {{IMAGE_NAME}}
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: {{IMAGE_NAME}}
  minReplicas: 2
  maxReplicas: 10
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 70
""",
    "deploy/kubernetes/ingress.example.yaml": r"""# OPTIONAL example. The model has no authentication: only apply this behind
# an ingress that authenticates callers. Set the host and ingress class for your cluster.
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: {{IMAGE_NAME}}
spec:
  ingressClassName: <INGRESS_CLASS>
  rules:
    - host: <HOSTNAME>
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: {{IMAGE_NAME}}
                port:
                  number: 80
""",
}
