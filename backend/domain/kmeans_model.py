import numpy as np
from sklearn.cluster import KMeans
from sklearn.preprocessing import StandardScaler

FEATURES = ("pitch_hz", "sustain_ms", "drop_db")


def vectors(rows):
    return np.asarray([[row[feature] for feature in FEATURES] for row in rows], dtype=float)


def classify(reference, production):
    raw_reference = vectors(reference)
    scale = StandardScaler().fit(raw_reference)
    model = KMeans(n_clusters=3, random_state=117, n_init=16).fit(scale.transform(raw_reference))
    ordered_centers = sorted(range(3), key=lambda i: tuple(model.cluster_centers_[i]))
    grade = {label: rank + 1 for rank, label in enumerate(ordered_centers)}
    production_vectors = scale.transform(vectors(production))
    labels = model.predict(production_vectors)
    distances = model.transform(production_vectors)
    grades = [
        {"serial": entry["serial"], "band": grade[int(label)], "distance": round(float(distances[i, label]), 5),
         **{feature: float(entry[feature]) for feature in FEATURES}}
        for i, (entry, label) in enumerate(zip(production, labels, strict=True))
    ]
    centroids = [
        {"band": grade[label], **dict(zip(FEATURES, values.round(3).tolist(), strict=True))}
        for label, values in enumerate(scale.inverse_transform(model.cluster_centers_))
    ]
    return grades, {"reference_count": len(reference), "inertia": round(float(model.inertia_), 5),
                    "centroids": sorted(centroids, key=lambda center: center["band"])}
