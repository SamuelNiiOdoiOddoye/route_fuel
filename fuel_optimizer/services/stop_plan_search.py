"""Exact dynamic-programming search for fuel-stop plans.

The route is a directed acyclic graph: stations are ordered by their
projected distance along the route, and an edge exists only when the vehicle
can safely travel between its endpoints.

The one-cent purchase rounding creates a small arrival-fuel remainder at
intermediate stations. That remainder is determined by the cumulative route
distance, starting fuel, and conservative MPG, so it can be calculated for
each station without retaining the entire preceding path. This makes the
optimization state Markovian and allows exact dynamic programming.
"""

from bisect import bisect_right
from dataclasses import dataclass
from statistics import median
from typing import Any

from fuel_optimizer.services.fuel_calculator import (
    MINIMUM_FUEL_RESERVE_GALLONS,
)
from fuel_optimizer.services.stop_optimizer_utils import (
    FUEL_COMPARISON_TOLERANCE,
    StopOptimizationError,
    round_purchase_up,
)
from fuel_optimizer.services.stop_plan_evaluation import _evaluate_plan


@dataclass(frozen=True)
class _PathNode:
    """Persistent linked path node; appending a station is O(1)."""

    station_index: int
    previous: "_PathNode | None"


@dataclass(frozen=True)
class _PlanLabel:
    """Best objective values and linked path reaching one station state."""

    primary: float
    secondary: float
    tertiary: float
    path_node: _PathNode | None
    stop_count: int

    @property
    def key(self) -> tuple[float, int, float, float]:
        """Return the deterministic objective and stop-count key."""
        return (
            self.primary,
            self.stop_count,
            self.secondary,
            self.tertiary,
        )


def _reconstruct_path(path_node: _PathNode | None) -> tuple[int, ...]:
    """Rebuild station indices once, after the optimal path is selected."""
    path = []
    current = path_node
    while current is not None:
        path.append(current.station_index)
        current = current.previous
    path.reverse()
    return tuple(path)


def _normal_arrival_fuel(
    route_distance_miles: float,
    current_fuel_gallons: float,
    lower_mpg: float,
) -> float:
    """Calculate fuel on arrival after at least one preceding refuel stop.

    Every intermediate purchase is rounded upward to 0.01 gallons. The
    resulting surplus is the cumulative fuel remainder modulo 0.01 gallons.
    It is independent of which earlier stations were selected.
    """
    unrefuelled_fuel = (
        current_fuel_gallons - route_distance_miles / lower_mpg
    )
    remainder = (
        unrefuelled_fuel - MINIMUM_FUEL_RESERVE_GALLONS
    ) % 0.01

    # Snap only values effectively equal to zero; a remainder near one cent
    # is real surplus created by a very small positive purchase.
    if remainder < FUEL_COMPARISON_TOLERANCE:
        remainder = 0.0

    return MINIMUM_FUEL_RESERVE_GALLONS + remainder


def _purchase_quantity(
    *,
    distance_miles: float,
    arrival_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    required_arrival_reserve: float,
) -> float | None:
    """Return the exact evaluator-compatible purchase, or None if unsafe."""
    if distance_miles <= 0:
        return None

    required_departure_fuel = (
        distance_miles / lower_mpg + required_arrival_reserve
    )

    if (
        required_departure_fuel
        > tank_capacity_gallons + FUEL_COMPARISON_TOLERANCE
    ):
        return None

    raw_purchase = max(
        0.0,
        required_departure_fuel - arrival_fuel_gallons,
    )
    if raw_purchase <= FUEL_COMPARISON_TOLERANCE:
        return None

    purchase_quantity = round_purchase_up(raw_purchase)
    available_tank_space = tank_capacity_gallons - arrival_fuel_gallons

    if (
        purchase_quantity
        > available_tank_space + FUEL_COMPARISON_TOLERANCE
    ):
        return None

    return purchase_quantity


def _station_score(
    *,
    label: _PlanLabel,
    station: dict[str, Any],
    purchase_quantity: float,
    preference: str,
    median_price: float,
    next_station_index: int | None,
) -> _PlanLabel:
    """Add one station's purchase and preference contribution to a label."""
    price = float(station["_price"])
    purchase_cost = purchase_quantity * price
    detour = float(station["distance_from_route_miles"])
    price_deviation = abs(round(price, 4) - median_price)

    if preference == "cheapest":
        contributions = (purchase_cost, detour, price_deviation)
    elif preference == "expensive":
        # The public preference intentionally means highest purchase cost.
        contributions = (-purchase_cost, detour, price_deviation)
    elif preference == "moderate":
        contributions = (price_deviation, purchase_cost, detour)
    else:
        contributions = (detour, purchase_cost, price_deviation)

    path_node = label.path_node
    stop_count = label.stop_count
    if next_station_index is not None:
        path_node = _PathNode(
            station_index=next_station_index,
            previous=label.path_node,
        )
        stop_count += 1

    return _PlanLabel(
        primary=label.primary + contributions[0],
        secondary=label.secondary + contributions[1],
        tertiary=label.tertiary + contributions[2],
        path_node=path_node,
        stop_count=stop_count,
    )


def _initial_labels(
    *,
    stations: list[dict[str, Any]],
    route_distances: list[float],
    current_fuel_gallons: float,
    lower_mpg: float,
) -> tuple[list[float | None], list[_PlanLabel | None]]:
    """Build first-stop arrival fuel and labels reachable from the origin."""
    first_arrivals: list[float | None] = [None] * len(stations)
    first_labels: list[_PlanLabel | None] = [None] * len(stations)

    for index, station in enumerate(stations):
        distance = route_distances[index]
        if distance <= 0:
            continue

        arrival_fuel = current_fuel_gallons - distance / lower_mpg
        if (
            arrival_fuel + FUEL_COMPARISON_TOLERANCE
            < MINIMUM_FUEL_RESERVE_GALLONS
        ):
            continue

        first_arrivals[index] = arrival_fuel
        first_labels[index] = _PlanLabel(
            primary=0.0,
            secondary=0.0,
            tertiary=0.0,
            path_node=_PathNode(station_index=index, previous=None),
            stop_count=1,
        )

    return first_arrivals, first_labels


def _next_station_limit(
    *,
    index: int,
    route_distances: list[float],
    tank_capacity_gallons: float,
    lower_mpg: float,
) -> int:
    """Return the last later station within the hard intermediate-leg range."""
    maximum_leg_distance = max(
        0.0,
        (tank_capacity_gallons - MINIMUM_FUEL_RESERVE_GALLONS)
        * lower_mpg,
    )
    maximum_distance = (
        route_distances[index]
        + maximum_leg_distance
        + FUEL_COMPARISON_TOLERANCE
    )
    return bisect_right(
        route_distances,
        maximum_distance,
        lo=index + 1,
    )


def _feasible_stop_counts(
    *,
    stations: list[dict[str, Any]],
    route_distance_miles: float,
    current_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    destination_reserve_gallons: float,
) -> int:
    """Return a bitset containing every feasible stop count.

    Bit n is set exactly when a safe route exists using n station stops.
    This pass is used only when the caller supplied a target count, allowing
    the nearest feasible count to be found without repeatedly solving every
    possible count.
    """
    route_distances = [
        station["route_distance_miles"] for station in stations
    ]
    first_arrivals, first_labels = _initial_labels(
        stations=stations,
        route_distances=route_distances,
        current_fuel_gallons=current_fuel_gallons,
        lower_mpg=lower_mpg,
    )
    normal_arrivals = [
        _normal_arrival_fuel(distance, current_fuel_gallons, lower_mpg)
        for distance in route_distances
    ]

    feasible_counts = 0
    direct_arrival = (
        current_fuel_gallons - route_distance_miles / lower_mpg
    )
    if (
        direct_arrival + FUEL_COMPARISON_TOLERANCE
        >= destination_reserve_gallons
    ):
        feasible_counts |= 1

    normal_counts = [0] * len(stations)

    for index, station in enumerate(stations):
        first_arrival = first_arrivals[index]
        if first_arrival is not None and first_labels[index] is not None:
            final_quantity = _purchase_quantity(
                distance_miles=route_distance_miles - route_distances[index],
                arrival_fuel_gallons=first_arrival,
                tank_capacity_gallons=tank_capacity_gallons,
                lower_mpg=lower_mpg,
                required_arrival_reserve=destination_reserve_gallons,
            )
            if final_quantity is not None:
                feasible_counts |= 1 << 1

            end_index = _next_station_limit(
                index=index,
                route_distances=route_distances,
                tank_capacity_gallons=tank_capacity_gallons,
                lower_mpg=lower_mpg,
            )
            for next_index in range(index + 1, end_index):
                quantity = _purchase_quantity(
                    distance_miles=(
                        route_distances[next_index] - route_distances[index]
                    ),
                    arrival_fuel_gallons=first_arrival,
                    tank_capacity_gallons=tank_capacity_gallons,
                    lower_mpg=lower_mpg,
                    required_arrival_reserve=MINIMUM_FUEL_RESERVE_GALLONS,
                )
                if quantity is not None:
                    normal_counts[next_index] |= 1 << 2

        reachable_counts = normal_counts[index]
        if not reachable_counts:
            continue

        final_quantity = _purchase_quantity(
            distance_miles=route_distance_miles - route_distances[index],
            arrival_fuel_gallons=normal_arrivals[index],
            tank_capacity_gallons=tank_capacity_gallons,
            lower_mpg=lower_mpg,
            required_arrival_reserve=destination_reserve_gallons,
        )
        if final_quantity is not None:
            feasible_counts |= reachable_counts

        end_index = _next_station_limit(
            index=index,
            route_distances=route_distances,
            tank_capacity_gallons=tank_capacity_gallons,
            lower_mpg=lower_mpg,
        )
        for next_index in range(index + 1, end_index):
            quantity = _purchase_quantity(
                distance_miles=(
                    route_distances[next_index] - route_distances[index]
                ),
                arrival_fuel_gallons=normal_arrivals[index],
                tank_capacity_gallons=tank_capacity_gallons,
                lower_mpg=lower_mpg,
                required_arrival_reserve=MINIMUM_FUEL_RESERVE_GALLONS,
            )
            if quantity is not None:
                normal_counts[next_index] |= reachable_counts << 1

    return feasible_counts


def _find_best_exact_count(
    *,
    stations: list[dict[str, Any]],
    route_distance_miles: float,
    current_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    destination_reserve_gallons: float,
    stop_count: int,
    preference: str,
    median_price: float,
) -> _PlanLabel | None:
    """Find the best feasible path with exactly stop_count station stops."""
    if stop_count <= 0:
        return None

    route_distances = [
        station["route_distance_miles"] for station in stations
    ]
    first_arrivals, first_labels = _initial_labels(
        stations=stations,
        route_distances=route_distances,
        current_fuel_gallons=current_fuel_gallons,
        lower_mpg=lower_mpg,
    )
    normal_arrivals = [
        _normal_arrival_fuel(distance, current_fuel_gallons, lower_mpg)
        for distance in route_distances
    ]

    # Layer c contains the best label for reaching each station after c stops.
    layers: list[dict[int, _PlanLabel]] = [
        {} for _ in range(stop_count + 1)
    ]
    for index, label in enumerate(first_labels):
        if label is not None:
            layers[1][index] = label

    best_terminal: _PlanLabel | None = None

    for count in range(1, stop_count + 1):
        # Layers are populated by ascending source-station index, so dict
        # insertion order already follows route order without an extra sort.
        for index, label in layers[count].items():
            station = stations[index]
            arrival_fuel = (
                first_arrivals[index]
                if count == 1
                else normal_arrivals[index]
            )
            if arrival_fuel is None:
                continue

            if count == stop_count:
                purchase = _purchase_quantity(
                    distance_miles=(
                        route_distance_miles - route_distances[index]
                    ),
                    arrival_fuel_gallons=arrival_fuel,
                    tank_capacity_gallons=tank_capacity_gallons,
                    lower_mpg=lower_mpg,
                    required_arrival_reserve=destination_reserve_gallons,
                )
                if purchase is not None:
                    candidate = _station_score(
                        label=label,
                        station=station,
                        purchase_quantity=purchase,
                        preference=preference,
                        median_price=median_price,
                        next_station_index=None,
                    )
                    if (
                        best_terminal is None
                        or candidate.key < best_terminal.key
                    ):
                        best_terminal = candidate
                continue

            end_index = _next_station_limit(
                index=index,
                route_distances=route_distances,
                tank_capacity_gallons=tank_capacity_gallons,
                lower_mpg=lower_mpg,
            )
            for next_index in range(index + 1, end_index):
                purchase = _purchase_quantity(
                    distance_miles=(
                        route_distances[next_index] - route_distances[index]
                    ),
                    arrival_fuel_gallons=arrival_fuel,
                    tank_capacity_gallons=tank_capacity_gallons,
                    lower_mpg=lower_mpg,
                    required_arrival_reserve=MINIMUM_FUEL_RESERVE_GALLONS,
                )
                if purchase is None:
                    continue

                candidate = _station_score(
                    label=label,
                    station=station,
                    purchase_quantity=purchase,
                    preference=preference,
                    median_price=median_price,
                    next_station_index=next_index,
                )
                existing = layers[count + 1].get(next_index)
                if existing is None or candidate.key < existing.key:
                    layers[count + 1][next_index] = candidate

    return best_terminal


def _find_best_unconstrained(
    *,
    stations: list[dict[str, Any]],
    route_distance_miles: float,
    current_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    destination_reserve_gallons: float,
    preference: str,
    median_price: float,
    direct_plan: dict[str, Any] | None,
) -> _PlanLabel | None:
    """Find the globally best path when no stop count was requested."""
    route_distances = [
        station["route_distance_miles"] for station in stations
    ]
    first_arrivals, first_labels = _initial_labels(
        stations=stations,
        route_distances=route_distances,
        current_fuel_gallons=current_fuel_gallons,
        lower_mpg=lower_mpg,
    )
    normal_arrivals = [
        _normal_arrival_fuel(distance, current_fuel_gallons, lower_mpg)
        for distance in route_distances
    ]

    # The first-stop state has a different arrival fuel from later stops.
    # After the first refuel, arrival fuel at each station is path-independent.
    normal_labels: list[_PlanLabel | None] = [None] * len(stations)
    best_terminal: _PlanLabel | None = None

    if direct_plan is not None:
        best_terminal = _PlanLabel(
            primary=0.0,
            secondary=0.0,
            tertiary=0.0,
            path_node=None,
            stop_count=0,
        )

    for index, station in enumerate(stations):
        states = (
            (first_labels[index], first_arrivals[index]),
            (normal_labels[index], normal_arrivals[index]),
        )

        end_index = _next_station_limit(
            index=index,
            route_distances=route_distances,
            tank_capacity_gallons=tank_capacity_gallons,
            lower_mpg=lower_mpg,
        )

        for label, arrival_fuel in states:
            if label is None or arrival_fuel is None:
                continue

            final_purchase = _purchase_quantity(
                distance_miles=route_distance_miles - route_distances[index],
                arrival_fuel_gallons=arrival_fuel,
                tank_capacity_gallons=tank_capacity_gallons,
                lower_mpg=lower_mpg,
                required_arrival_reserve=destination_reserve_gallons,
            )
            if final_purchase is not None:
                candidate = _station_score(
                    label=label,
                    station=station,
                    purchase_quantity=final_purchase,
                    preference=preference,
                    median_price=median_price,
                    next_station_index=None,
                )
                if (
                    best_terminal is None
                    or candidate.key < best_terminal.key
                ):
                    best_terminal = candidate

            for next_index in range(index + 1, end_index):
                purchase = _purchase_quantity(
                    distance_miles=(
                        route_distances[next_index] - route_distances[index]
                    ),
                    arrival_fuel_gallons=arrival_fuel,
                    tank_capacity_gallons=tank_capacity_gallons,
                    lower_mpg=lower_mpg,
                    required_arrival_reserve=MINIMUM_FUEL_RESERVE_GALLONS,
                )
                if purchase is None:
                    continue

                candidate = _station_score(
                    label=label,
                    station=station,
                    purchase_quantity=purchase,
                    preference=preference,
                    median_price=median_price,
                    next_station_index=next_index,
                )
                existing = normal_labels[next_index]
                if existing is None or candidate.key < existing.key:
                    normal_labels[next_index] = candidate

    return best_terminal


def find_best_plan(
    *,
    stations: list[dict[str, Any]],
    route_distance_miles: float,
    current_fuel_gallons: float,
    tank_capacity_gallons: float,
    lower_mpg: float,
    average_mpg: float,
    destination_reserve_gallons: float,
    target_stop_count: int | None,
    preference: str,
) -> tuple[dict[str, Any] | None, int | None]:
    """Return the mathematically optimal feasible stop plan.

    The search is exact over the supplied, route-positioned station set.
    With no target count, a DAG dynamic program runs in O(E), where E is the
    number of fuel-reachable station-to-station transitions. With a target,
    a bitset reachability pass identifies the nearest feasible stop count,
    followed by an exact O(K*E) dynamic program for that count.
    """
    median_price = (
        median(float(station["_price"]) for station in stations)
        if stations
        else 0.0
    )

    direct_plan = _evaluate_plan(
        selected_stations=(),
        route_distance_miles=route_distance_miles,
        current_fuel_gallons=current_fuel_gallons,
        tank_capacity_gallons=tank_capacity_gallons,
        lower_mpg=lower_mpg,
        average_mpg=average_mpg,
        destination_reserve_gallons=destination_reserve_gallons,
    )

    if target_stop_count is None:
        best_label = _find_best_unconstrained(
            stations=stations,
            route_distance_miles=route_distance_miles,
            current_fuel_gallons=current_fuel_gallons,
            tank_capacity_gallons=tank_capacity_gallons,
            lower_mpg=lower_mpg,
            destination_reserve_gallons=destination_reserve_gallons,
            preference=preference,
            median_price=median_price,
            direct_plan=direct_plan,
        )
        if best_label is None:
            return None, None
        selected_count = best_label.stop_count
        selected_indices = _reconstruct_path(best_label.path_node)
        selected_stations = tuple(
            stations[index] for index in selected_indices
        )
    else:
        feasible_counts = _feasible_stop_counts(
            stations=stations,
            route_distance_miles=route_distance_miles,
            current_fuel_gallons=current_fuel_gallons,
            tank_capacity_gallons=tank_capacity_gallons,
            lower_mpg=lower_mpg,
            destination_reserve_gallons=destination_reserve_gallons,
        )
        available_counts = [
            count
            for count in range(len(stations) + 1)
            if feasible_counts & (1 << count)
        ]
        if not available_counts:
            return None, None

        selected_count = min(
            available_counts,
            key=lambda count: (
                abs(count - target_stop_count),
                count,
            ),
        )
        if selected_count == 0:
            return direct_plan, 0

        best_label = _find_best_exact_count(
            stations=stations,
            route_distance_miles=route_distance_miles,
            current_fuel_gallons=current_fuel_gallons,
            tank_capacity_gallons=tank_capacity_gallons,
            lower_mpg=lower_mpg,
            destination_reserve_gallons=destination_reserve_gallons,
            stop_count=selected_count,
            preference=preference,
            median_price=median_price,
        )
        if best_label is None:
            raise StopOptimizationError(
                "Exact stop-count reachability and optimization disagreed."
            )
        selected_indices = _reconstruct_path(best_label.path_node)
        selected_stations = tuple(
            stations[index] for index in selected_indices
        )

    plan = _evaluate_plan(
        selected_stations=selected_stations,
        route_distance_miles=route_distance_miles,
        current_fuel_gallons=current_fuel_gallons,
        tank_capacity_gallons=tank_capacity_gallons,
        lower_mpg=lower_mpg,
        average_mpg=average_mpg,
        destination_reserve_gallons=destination_reserve_gallons,
    )
    if plan is None:
        raise StopOptimizationError(
            "The exact optimizer produced a plan that failed safety validation."
        )

    return plan, selected_count
